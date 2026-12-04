import XCTest

final class PendingCorrectionPairingTests: XCTestCase {
    private struct Fixture: Decodable {
        let origin: String
        let timezone: String
        let existingKey: String
        let blockedCode: String
    }

    @MainActor
    func testFreshInvitationCannotReplacePairingWhileAnApprovedCorrectionIsSaved() throws {
        continueAfterFailure = false
        let configuration = try XCTUnwrap(ProcessInfo.processInfo.environment["FITNESSLOG_CORRECTION_TEST_FIXTURE"])
        let fixture = try JSONDecoder().decode(Fixture.self, from: Data(configuration.utf8))
        let app = XCUIApplication()
        app.launch()

        let setup = app.buttons["Set up server"]
        XCTAssertTrue(setup.waitForExistence(timeout: 10))
        setup.tap()
        let address = app.textFields["server-address"]
        XCTAssertTrue(address.waitForExistence(timeout: 10))
        address.tap()
        address.typeText(fixture.origin)
        app.buttons["Use an existing sync key"].tap()
        let zone = app.textFields["manual-reporting-timezone"]
        XCTAssertTrue(zone.waitForExistence(timeout: 10))
        let current = try XCTUnwrap(zone.value as? String)
        if current != fixture.timezone {
            zone.coordinate(withNormalizedOffset: CGVector(dx: 0.9, dy: 0.5)).tap()
            zone.typeText(String(repeating: XCUIKeyboardKey.delete.rawValue, count: current.count) + fixture.timezone)
        }
        let existingKey = app.secureTextFields["manual-health-sync-key"]
        scroll(in: app, toward: existingKey, down: true)
        existingKey.tap()
        existingKey.typeText(fixture.existingKey)
        let connect = app.buttons["Connect"]
        scroll(in: app, toward: connect, down: true)
        XCTAssertTrue(connect.exists)
        connect.tap()
        XCTAssertTrue(app.buttons["Disconnect"].waitForExistence(timeout: 10))

        let invitation = app.secureTextFields["pairing-code"]
        scroll(in: app, toward: invitation, down: false)
        invitation.tap()
        invitation.typeText(fixture.blockedCode)
        app.buttons["Pair with code"].tap()
        let confirmation = app.buttons["Pair this iPhone"]
        XCTAssertTrue(confirmation.waitForExistence(timeout: 10))
        confirmation.tap()
        let rejection = app.staticTexts.containing(NSPredicate(format: "label BEGINSWITH %@",
            "Finish the saved Health upload for this connection before pairing a new device.")).firstMatch
        scroll(in: app, toward: rejection, down: true)
        XCTAssertTrue(rejection.waitForExistence(timeout: 10))

        app.terminate()
        app.launch()
        let settings = app.buttons["Settings"]
        XCTAssertTrue(settings.waitForExistence(timeout: 10))
        settings.tap()
        XCTAssertTrue(address.waitForExistence(timeout: 10))
        XCTAssertEqual(address.value as? String, fixture.origin)
        app.buttons["Use an existing sync key"].tap()
        XCTAssertEqual(zone.value as? String, fixture.timezone)
        let permission = app.buttons["Allow Apple Health access"]
        scroll(in: app, toward: permission, down: true)
        XCTAssertTrue(permission.exists)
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
