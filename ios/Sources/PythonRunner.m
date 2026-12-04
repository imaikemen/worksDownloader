#import "PythonRunner.h"
#include <Python/Python.h>

// Keep Swift @_cdecl symbols alive against Release dead-code stripping so
// Python's ctypes.CDLL(None) can always resolve them via dlsym(RTLD_DEFAULT, ...).
extern char * _Nullable works_ios_bridge_call(const char *action, const char *payload);
extern char * _Nullable works_ios_media_call(const char *op, const char *payload);
extern void works_ios_free_str(char * _Nullable ptr);

__attribute__((used)) static const void * const kWorksIOSExportedSymbols[] = {
    (const void *)&works_ios_bridge_call,
    (const void *)&works_ios_media_call,
    (const void *)&works_ios_free_str,
};

static NSError *MakePythonError(NSString *message) {
    return [NSError errorWithDomain:@"io.worksdownloader.ios.python"
                               code:1
                           userInfo:@{NSLocalizedDescriptionKey: message ?: @"Python runtime error"}];
}

static NSString *FetchPythonExceptionSummary(void) {
    if (!PyErr_Occurred()) {
        return @"Unknown Python error";
    }
    PyObject *exc = PyErr_GetRaisedException();
    if (!exc) {
        return @"Python exception occurred";
    }
    NSString *summary = @"Python exception";
    PyObject *tbMod = PyImport_ImportModule("traceback");
    if (tbMod) {
        PyObject *fmt = PyObject_GetAttrString(tbMod, "format_exception");
        if (fmt && PyCallable_Check(fmt)) {
            PyObject *lines = PyObject_CallOneArg(fmt, exc);
            if (lines) {
                PyObject *sep = PyUnicode_FromString("");
                PyObject *joined = sep ? PyUnicode_Join(sep, lines) : NULL;
                if (joined) {
                    const char *utf8 = PyUnicode_AsUTF8(joined);
                    if (utf8) {
                        summary = [NSString stringWithUTF8String:utf8] ?: summary;
                    }
                    Py_DECREF(joined);
                }
                Py_XDECREF(sep);
                Py_DECREF(lines);
            }
        }
        Py_XDECREF(fmt);
        Py_DECREF(tbMod);
    }
    if ([summary isEqualToString:@"Python exception"]) {
        PyObject *strObj = PyObject_Str(exc);
        if (strObj) {
            const char *utf8 = PyUnicode_AsUTF8(strObj);
            if (utf8) {
                summary = [NSString stringWithUTF8String:utf8] ?: summary;
            }
            Py_DECREF(strObj);
        }
    }
    Py_DECREF(exc);
    PyErr_Clear();
    return summary;
}

@interface PythonRunner ()
@property (nonatomic, assign) BOOL interpreterReady;
@property (nonatomic, strong, nullable) NSDictionary<NSString *, id> *cachedConnection;
@property (nonatomic, assign) PyThreadState *mainThreadState;
@end

@implementation PythonRunner

+ (instancetype)shared {
    static PythonRunner *instance = nil;
    static dispatch_once_t onceToken;
    dispatch_once(&onceToken, ^{
        instance = [[PythonRunner alloc] init];
    });
    return instance;
}

- (BOOL)ensureInitializedWithError:(NSError * _Nullable * _Nullable)error {
    if (self.interpreterReady) {
        return YES;
    }

    // Touch anchor symbol table so the compiler never optimizes it away.
    if (kWorksIOSExportedSymbols[0] == NULL) {
        NSLog(@"[WorksDownloader] Native symbol table warning");
    }

    NSString *locale = [NSString stringWithFormat:@"%@.UTF-8", NSLocale.currentLocale.localeIdentifier];
    setenv("LANG", locale.UTF8String, 1);

    NSString *resourcePath = NSBundle.mainBundle.resourcePath;
    if (!resourcePath) {
        if (error) *error = MakePythonError(@"App bundle resourcePath unavailable.");
        return NO;
    }
    NSString *pythonHome = [resourcePath stringByAppendingPathComponent:@"python"];
    NSString *stdlibPath = [pythonHome stringByAppendingPathComponent:@"lib/python3.13"];
    NSString *dynloadPath = [stdlibPath stringByAppendingPathComponent:@"lib-dynload"];
    NSString *appPath = [resourcePath stringByAppendingPathComponent:@"app"];

    PyPreConfig preconfig;
    PyConfig config;
    PyPreConfig_InitIsolatedConfig(&preconfig);
    PyConfig_InitIsolatedConfig(&config);

    preconfig.utf8_mode = 1;
    preconfig.configure_locale = 1;

    config.buffered_stdio = 0;
    config.write_bytecode = 0;
    // Initialized on a background queue; avoid installing signal handlers off main thread.
    config.install_signal_handlers = 0;
    config.module_search_paths_set = 1;

    PyStatus status = Py_PreInitialize(&preconfig);
    if (PyStatus_Exception(status)) {
        NSString *msg = [NSString stringWithFormat:@"Py_PreInitialize failed: %s", status.err_msg ?: "unknown"];
        PyConfig_Clear(&config);
        if (error) *error = MakePythonError(msg);
        return NO;
    }

    wchar_t *homeW = Py_DecodeLocale(pythonHome.UTF8String, NULL);
    status = PyConfig_SetString(&config, &config.home, homeW);
    PyMem_RawFree(homeW);
    if (PyStatus_Exception(status)) {
        NSString *msg = [NSString stringWithFormat:@"Set PYTHONHOME failed: %s", status.err_msg ?: "unknown"];
        PyConfig_Clear(&config);
        if (error) *error = MakePythonError(msg);
        return NO;
    }

    status = PyConfig_Read(&config);
    if (PyStatus_Exception(status)) {
        NSString *msg = [NSString stringWithFormat:@"PyConfig_Read failed: %s", status.err_msg ?: "unknown"];
        PyConfig_Clear(&config);
        if (error) *error = MakePythonError(msg);
        return NO;
    }

    NSArray<NSString *> *searchPaths = @[stdlibPath, dynloadPath, appPath];
    for (NSString *entry in searchPaths) {
        wchar_t *wpath = Py_DecodeLocale(entry.UTF8String, NULL);
        status = PyWideStringList_Append(&config.module_search_paths, wpath);
        PyMem_RawFree(wpath);
        if (PyStatus_Exception(status)) {
            NSString *msg = [NSString stringWithFormat:@"Append PYTHONPATH failed: %s", status.err_msg ?: "unknown"];
            PyConfig_Clear(&config);
            if (error) *error = MakePythonError(msg);
            return NO;
        }
    }

    status = Py_InitializeFromConfig(&config);
    PyConfig_Clear(&config);
    if (PyStatus_Exception(status)) {
        NSString *msg = [NSString stringWithFormat:@"Py_InitializeFromConfig failed: %s", status.err_msg ?: "unknown"];
        if (error) *error = MakePythonError(msg);
        return NO;
    }

    // Release the GIL so Python background HTTP threads and future PyGILState_Ensure calls never deadlock.
    self.mainThreadState = PyEval_SaveThread();
    self.interpreterReady = YES;
    return YES;
}

- (nullable NSDictionary<NSString *, id> *)startWithBundlePath:(NSString *)bundlePath
                                                     statePath:(NSString *)statePath
                                                   archivePath:(NSString *)archivePath
                                                         error:(NSError * _Nullable * _Nullable)error {
    @synchronized (self) {
        if (self.cachedConnection) {
            return self.cachedConnection;
        }
        if (![self ensureInitializedWithError:error]) {
            return nil;
        }

        PyGILState_STATE gstate = PyGILState_Ensure();
        NSMutableDictionary<NSString *, id> *resultDict = nil;
        NSString *failureMessage = nil;

        PyObject *module = PyImport_ImportModule("works_ios");
        if (!module) {
            failureMessage = FetchPythonExceptionSummary();
        } else {
            PyObject *startFn = PyObject_GetAttrString(module, "start");
            if (startFn && PyCallable_Check(startFn)) {
                PyObject *args = Py_BuildValue("(sss)", bundlePath.UTF8String, statePath.UTF8String, archivePath.UTF8String);
                PyObject *ret = args ? PyObject_CallObject(startFn, args) : NULL;
                Py_XDECREF(args);
                if (ret && PyUnicode_Check(ret)) {
                    const char *jsonUtf8 = PyUnicode_AsUTF8(ret);
                    if (jsonUtf8) {
                        NSData *data = [NSData dataWithBytes:jsonUtf8 length:strlen(jsonUtf8)];
                        id parsed = [NSJSONSerialization JSONObjectWithData:data options:0 error:nil];
                        if ([parsed isKindOfClass:[NSDictionary class]]) {
                            resultDict = [(NSDictionary *)parsed mutableCopy];
                        }
                    }
                    Py_DECREF(ret);
                } else {
                    failureMessage = FetchPythonExceptionSummary();
                    Py_XDECREF(ret);
                }
            } else {
                failureMessage = @"works_ios.start is missing or not callable";
            }
            Py_XDECREF(startFn);

            if (resultDict) {
                PyObject *checkFn = PyObject_GetAttrString(module, "check_components");
                if (checkFn && PyCallable_Check(checkFn)) {
                    PyObject *checkRet = PyObject_CallNoArgs(checkFn);
                    if (checkRet && PyUnicode_Check(checkRet)) {
                        const char *errUtf8 = PyUnicode_AsUTF8(checkRet);
                        if (errUtf8 && strlen(errUtf8) > 0) {
                            resultDict[@"component_error"] = [NSString stringWithUTF8String:errUtf8];
                        }
                    } else if (!checkRet) {
                        PyErr_Clear();
                    }
                    Py_XDECREF(checkRet);
                }
                Py_XDECREF(checkFn);
            }
            Py_DECREF(module);
        }

        PyGILState_Release(gstate);

        if (!resultDict) {
            NSLog(@"[WorksDownloader] Engine start failed:\n%@", failureMessage);
            if (error) *error = MakePythonError(failureMessage ?: @"下载组件启动失败，请重试。");
            return nil;
        }
        self.cachedConnection = [resultDict copy];
        return self.cachedConnection;
    }
}

- (NSDictionary<NSString *, id> *)saveLoginForPlatform:(NSString *)platform
                                           cookiesJSON:(NSString *)cookiesJSON {
    if (!self.interpreterReady) {
        return @{@"ok": @NO, @"error": @"下载引擎尚未启动。"};
    }
    PyGILState_STATE gstate = PyGILState_Ensure();
    NSDictionary<NSString *, id> *parsed = @{@"ok": @NO, @"error": @"同步登录失败。"};
    PyObject *module = PyImport_ImportModule("works_ios");
    if (module) {
        PyObject *fn = PyObject_GetAttrString(module, "save_login");
        if (fn && PyCallable_Check(fn)) {
            PyObject *args = Py_BuildValue("(ss)", platform.UTF8String, cookiesJSON.UTF8String);
            PyObject *ret = args ? PyObject_CallObject(fn, args) : NULL;
            Py_XDECREF(args);
            if (ret && PyUnicode_Check(ret)) {
                const char *utf8 = PyUnicode_AsUTF8(ret);
                if (utf8) {
                    NSData *data = [NSData dataWithBytes:utf8 length:strlen(utf8)];
                    id obj = [NSJSONSerialization JSONObjectWithData:data options:0 error:nil];
                    if ([obj isKindOfClass:[NSDictionary class]]) {
                        parsed = (NSDictionary *)obj;
                    }
                }
            } else {
                NSLog(@"[WorksDownloader] save_login error: %@", FetchPythonExceptionSummary());
            }
            Py_XDECREF(ret);
        }
        Py_XDECREF(fn);
        Py_DECREF(module);
    } else {
        PyErr_Clear();
    }
    PyGILState_Release(gstate);
    return parsed;
}

- (BOOL)isBusy {
    if (!self.interpreterReady) {
        return NO;
    }
    PyGILState_STATE gstate = PyGILState_Ensure();
    BOOL active = NO;
    PyObject *module = PyImport_ImportModule("works_ios");
    if (module) {
        PyObject *fn = PyObject_GetAttrString(module, "busy");
        if (fn && PyCallable_Check(fn)) {
            PyObject *ret = PyObject_CallNoArgs(fn);
            if (ret) {
                active = PyObject_IsTrue(ret) == 1;
                Py_DECREF(ret);
            } else {
                PyErr_Clear();
            }
        }
        Py_XDECREF(fn);
        Py_DECREF(module);
    } else {
        PyErr_Clear();
    }
    PyGILState_Release(gstate);
    return active;
}

- (nullable NSDictionary<NSString *, id> *)ensureServerAlive {
    if (!self.interpreterReady) {
        return nil;
    }
    PyGILState_STATE gstate = PyGILState_Ensure();
    NSDictionary<NSString *, id> *parsed = nil;
    PyObject *module = PyImport_ImportModule("works_ios");
    if (module) {
        PyObject *fn = PyObject_GetAttrString(module, "ensure_server_alive");
        if (fn && PyCallable_Check(fn)) {
            PyObject *ret = PyObject_CallNoArgs(fn);
            if (ret && PyUnicode_Check(ret)) {
                const char *utf8 = PyUnicode_AsUTF8(ret);
                if (utf8) {
                    NSData *data = [NSData dataWithBytes:utf8 length:strlen(utf8)];
                    id obj = [NSJSONSerialization JSONObjectWithData:data options:0 error:nil];
                    if ([obj isKindOfClass:[NSDictionary class]]) {
                        parsed = (NSDictionary *)obj;
                    }
                }
            } else if (!ret) {
                PyErr_Clear();
            }
            Py_XDECREF(ret);
        }
        Py_XDECREF(fn);
        Py_DECREF(module);
    } else {
        PyErr_Clear();
    }
    PyGILState_Release(gstate);
    if (parsed && [parsed[@"ok"] boolValue] && parsed[@"url"] && parsed[@"token"]) {
        @synchronized (self) {
            NSMutableDictionary *updated = self.cachedConnection
                ? [self.cachedConnection mutableCopy]
                : [NSMutableDictionary dictionary];
            updated[@"url"] = parsed[@"url"];
            updated[@"token"] = parsed[@"token"];
            self.cachedConnection = [updated copy];
        }
    }
    return parsed;
}

- (void)onEnterBackground {
    if (!self.interpreterReady) {
        return;
    }
    PyGILState_STATE gstate = PyGILState_Ensure();
    PyObject *module = PyImport_ImportModule("works_ios");
    if (module) {
        PyObject *fn = PyObject_GetAttrString(module, "on_enter_background");
        if (fn && PyCallable_Check(fn)) {
            PyObject *ret = PyObject_CallNoArgs(fn);
            Py_XDECREF(ret);
            if (!ret) PyErr_Clear();
        }
        Py_XDECREF(fn);
        Py_DECREF(module);
    } else {
        PyErr_Clear();
    }
    PyGILState_Release(gstate);
}

- (void)stopEngine {
    if (!self.interpreterReady) {
        return;
    }
    PyGILState_STATE gstate = PyGILState_Ensure();
    PyObject *module = PyImport_ImportModule("works_ios");
    if (module) {
        PyObject *fn = PyObject_GetAttrString(module, "stop");
        if (fn && PyCallable_Check(fn)) {
            PyObject *ret = PyObject_CallNoArgs(fn);
            Py_XDECREF(ret);
            if (!ret) PyErr_Clear();
        }
        Py_XDECREF(fn);
        Py_DECREF(module);
    } else {
        PyErr_Clear();
    }
    PyGILState_Release(gstate);
    self.cachedConnection = nil;
}

@end
