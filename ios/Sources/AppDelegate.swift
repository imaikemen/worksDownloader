import UIKit

@main
final class AppDelegate: UIResponder, UIApplicationDelegate {
    var window: UIWindow?
    private var mainController: MainViewController?

    func application(
        _ application: UIApplication,
        didFinishLaunchingWithOptions launchOptions: [UIApplication.LaunchOptionsKey: Any]?
    ) -> Bool {
        let win = UIWindow(frame: UIScreen.main.bounds)
        let root = MainViewController()
        mainController = root
        win.rootViewController = root
        win.makeKeyAndVisible()
        window = win
        return true
    }

    func applicationWillEnterForeground(_ application: UIApplication) {
        mainController?.handleReturnToForeground()
    }
}
