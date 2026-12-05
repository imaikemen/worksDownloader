import UIKit

@main
final class AppDelegate: UIResponder, UIApplicationDelegate {
    var window: UIWindow?
    private var mainController: MainViewController?

    func application(
        _ application: UIApplication,
        didFinishLaunchingWithOptions launchOptions: [UIApplication.LaunchOptionsKey: Any]?
    ) -> Bool {
        PhotosAndStorage.shared.isPad = (UIDevice.current.userInterfaceIdiom == .pad)
        let win = UIWindow(frame: UIScreen.main.bounds)
        let root = MainViewController()
        mainController = root
        win.rootViewController = root
        win.makeKeyAndVisible()
        window = win
        return true
    }

    func applicationDidEnterBackground(_ application: UIApplication) {
        BackgroundTransfer.shared.applicationDidEnterBackground()
    }

    func applicationWillEnterForeground(_ application: UIApplication) {
        BackgroundTransfer.shared.applicationWillEnterForeground()
        mainController?.handleReturnToForeground()
    }

    func applicationDidReceiveMemoryWarning(_ application: UIApplication) {
        URLCache.shared.removeAllCachedResponses()
        DispatchQueue.global(qos: .utility).async {
            PythonRunner.shared().onEnterBackground()
        }
    }

    func application(
        _ application: UIApplication,
        handleEventsForBackgroundURLSession identifier: String,
        completionHandler: @escaping () -> Void
    ) {
        BackgroundTransfer.shared.registerBackgroundSessionCompletion(completionHandler)
    }
}
