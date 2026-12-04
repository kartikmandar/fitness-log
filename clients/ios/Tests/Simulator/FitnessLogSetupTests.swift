import XCTest

final class FitnessLogSetupTests: XCTestCase {
    @MainActor
    func testFreshSetupRejectsHTTPAndPersistsSyntheticPairingUntilDisconnect() {
        continueAfterFailure = false
        let app = XCUIApplication()
        let origin = "https://127.0.0.1:1"
        let key = "h1_\(String(repeating: "a", count: 22)).\(String(repeating: "b", count: 43))"
        app.launch()

        let setup = app.buttons["Set up server"]
        XCTAssertTrue(setup.waitForExistence(timeout: 10))
        setup.tap()

        let address = app.textFields["server-address"]
        let reportingZone = app.textFields["manual-reporting-timezone"]
        let syncKey = app.secureTextFields["manual-health-sync-key"]
        let codeField = app.secureTextFields["pairing-code"]
        let pairWithCode = app.buttons["Pair with code"]
        let connect = app.buttons["Connect"]
        let sleepStages = app.switches["share-sleep-stages"]
        XCTAssertTrue(address.waitForExistence(timeout: 10), app.debugDescription)
        XCTAssertFalse(pairWithCode.isEnabled)
        XCTAssertFalse(sleepStages.exists)
        app.buttons["Use an existing sync key"].tap()
        XCTAssertTrue(reportingZone.exists)
        XCTAssertFalse(connect.isEnabled)

        address.tap()
        address.typeText("http://127.0.0.1:1")
        syncKey.tap()
        syncKey.typeText(key)
        connect.tap()
        XCTAssertTrue(app.staticTexts["Enter an HTTPS server address with only the hostname and an optional port."].waitForExistence(timeout: 10))

        replaceText(in: address, with: origin)
        replaceText(in: reportingZone, with: "Etc/UTC")
        connect.tap()
        XCTAssertTrue(app.buttons["Disconnect"].waitForExistence(timeout: 10))

        let failedOrigin = "https://127.0.0.1:2"
        let invitation = "p1_" + String(repeating: "z", count: 32)
        replaceText(in: address, with: failedOrigin)
        codeField.tap()
        codeField.typeText(invitation)
        pairWithCode.tap()
        let pairConfirmation = app.buttons["Pair this iPhone"]
        XCTAssertTrue(pairConfirmation.waitForExistence(timeout: 10), app.debugDescription)
        XCTAssertTrue(app.staticTexts["Send the pairing code to \(failedOrigin)."].exists, app.debugDescription)
        pairConfirmation.tap()
        let pairingFailure = app.staticTexts["Pairing could not be confirmed. Check the connection and create a fresh code before trying again."]
        XCTAssertTrue(pairingFailure.waitForExistence(timeout: 20), app.debugDescription)
        XCTAssertFalse(pairWithCode.isEnabled)
        XCTAssertTrue(app.buttons["Disconnect"].exists)

        app.terminate()
        app.launch()
        let settings = app.buttons["Settings"]
        XCTAssertTrue(settings.waitForExistence(timeout: 10))
        settings.tap()
        XCTAssertTrue(address.waitForExistence(timeout: 10))
        app.buttons["Use an existing sync key"].tap()
        XCTAssertEqual(address.value as? String, origin)
        XCTAssertEqual(reportingZone.value as? String, "Etc/UTC")
        // Saving the same server with the empty replacement field requires a usable Keychain entry.
        XCTAssertTrue(syncKey.exists)
        app.buttons["Save connection"].tap()

        let status = app.staticTexts.containing(NSPredicate(format: "label BEGINSWITH %@", "Server saved.")).firstMatch
        scroll(in: app, toward: status, down: true)
        XCTAssertTrue(status.exists, app.debugDescription)
        let recentSync = app.buttons["Sync recent days now"]
        scroll(in: app, toward: recentSync, down: false)
        XCTAssertTrue(recentSync.exists)
        XCTAssertFalse(recentSync.isEnabled)
        XCTAssertFalse(app.buttons["Sync all granted history"].isEnabled)
        scroll(in: app, toward: sleepStages, down: false)
        XCTAssertTrue(sleepStages.exists, app.debugDescription)
        XCTAssertEqual(sleepStages.value as? String, "0")
        XCTAssertFalse(sleepStages.isEnabled)
        let weightCorrections = app.buttons["Review weight corrections"]
        scroll(in: app, toward: weightCorrections, down: true)
        XCTAssertTrue(weightCorrections.exists)
        XCTAssertFalse(weightCorrections.isEnabled)
        XCTAssertFalse(app.buttons["Retry approved weight correction"].exists)

        app.buttons["Done"].tap()
        settings.tap()
        let disconnect = app.buttons["Disconnect"]
        XCTAssertTrue(disconnect.waitForExistence(timeout: 10))
        XCTAssertTrue(disconnect.isHittable)
        disconnect.tap()
        // The confirmation may appear in the sheet or the unpaired home screen.
        let unpaired = app.buttons.matching(NSPredicate(format: "label IN %@", ["Pair with code", "Set up server"]))
        XCTAssertTrue(unpaired.firstMatch.waitForExistence(timeout: 10), app.debugDescription)
        app.terminate()
        app.launch()
        XCTAssertTrue(setup.waitForExistence(timeout: 10))
    }

    @MainActor
    func testOneTimeCodePairsOverTrustedHTTPSAndSurvivesRelaunch() throws {
        continueAfterFailure = false
        struct Fixture: Decodable {
            let origin: String
            let code: String
            let timezone: String
        }
        let bundle = Bundle(for: FitnessLogSetupTests.self)
        let configuration = try XCTUnwrap(bundle.url(forResource: "TestFixture", withExtension: "json"))
        let fixture = try JSONDecoder().decode(Fixture.self, from: Data(contentsOf: configuration))
        let app = XCUIApplication()
        app.launch()

        let setup = app.buttons["Set up server"]
        XCTAssertTrue(setup.waitForExistence(timeout: 10))
        setup.tap()
        let address = app.textFields["server-address"]
        XCTAssertTrue(address.waitForExistence(timeout: 10))
        address.tap()
        address.typeText(fixture.origin)
        let invitation = app.secureTextFields["pairing-code"]
        invitation.tap()
        invitation.typeText(fixture.code)
        app.buttons["Pair with code"].tap()
        let confirm = app.buttons["Pair this iPhone"]
        XCTAssertTrue(confirm.waitForExistence(timeout: 10))
        XCTAssertTrue(app.staticTexts["Send the pairing code to \(fixture.origin)."].exists)
        confirm.tap()
        XCTAssertTrue(app.buttons["Disconnect"].waitForExistence(timeout: 20), app.debugDescription)

        app.terminate()
        app.launch()
        let settings = app.buttons["Settings"]
        XCTAssertTrue(settings.waitForExistence(timeout: 10))
        settings.tap()
        XCTAssertTrue(address.waitForExistence(timeout: 10))
        XCTAssertEqual(address.value as? String, fixture.origin)
        app.buttons["Use an existing sync key"].tap()
        XCTAssertEqual(app.textFields["manual-reporting-timezone"].value as? String, fixture.timezone)
        // The empty replacement uses the previously stored per-device key after relaunch.
        app.buttons["Save connection"].tap()
        let saved = app.staticTexts.containing(NSPredicate(format: "label BEGINSWITH %@", "Server saved.")).firstMatch
        scroll(in: app, toward: saved, down: true)
        XCTAssertTrue(saved.exists, app.debugDescription)
        app.buttons["Done"].tap()
        settings.tap()
        app.buttons["Disconnect"].tap()
        app.terminate()
        app.launch()
        XCTAssertTrue(app.buttons["Set up server"].waitForExistence(timeout: 10), app.debugDescription)
    }

    @MainActor
    private func replaceText(in field: XCUIElement, with replacement: String) {
        guard let current = field.value as? String else {
            XCTFail("Text field value was unavailable")
            return
        }
        field.coordinate(withNormalizedOffset: CGVector(dx: 0.9, dy: 0.5)).tap()
        field.typeText(String(repeating: XCUIKeyboardKey.delete.rawValue, count: current.count) + replacement)
    }

    @MainActor
    private func scroll(in app: XCUIApplication, toward element: XCUIElement, down: Bool) {
        let list = app.collectionViews.firstMatch
        let surface = list.exists ? list : app
        for _ in 0..<4 {
            if element.exists && surface.frame.intersects(element.frame) { return }
            if down { surface.swipeUp() } else { surface.swipeDown() }
        }
    }
}
