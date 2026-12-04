#import <Foundation/Foundation.h>

NS_ASSUME_NONNULL_BEGIN

@interface PythonRunner : NSObject

+ (instancetype)shared;

/// Initialize CPython 3.13 once and invoke ``works_ios.start(bundle, state, archive)``.
/// Returns parsed JSON dictionary containing ``url``, ``token``, ``cookieName``, and optional ``component_error``.
- (nullable NSDictionary<NSString *, id> *)startWithBundlePath:(NSString *)bundlePath
                                                     statePath:(NSString *)statePath
                                                   archivePath:(NSString *)archivePath
                                                         error:(NSError * _Nullable * _Nullable)error;

/// Invoke ``works_ios.save_login(platform, cookiesJSON)`` and return parsed JSON result.
- (NSDictionary<NSString *, id> *)saveLoginForPlatform:(NSString *)platform
                                           cookiesJSON:(NSString *)cookiesJSON;

/// Invoke ``works_ios.busy()``.
- (BOOL)isBusy;

/// Probe local 127.0.0.1 HTTP server after foreground resume and rebind if iOS suspended the socket.
- (nullable NSDictionary<NSString *, id> *)ensureServerAlive;

/// Release idle keep-alive sockets and run Python GC before iOS suspension / on memory warning.
- (void)onEnterBackground;

/// Invoke ``works_ios.stop()``.
- (void)stopEngine;

@end

NS_ASSUME_NONNULL_END
