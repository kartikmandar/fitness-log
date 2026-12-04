# Privacy and data handling

This notice describes the self-hosted Fitness Log source release. The web app connects to the installation you open. The optional iPhone and Android companions send health uploads to the trusted HTTPS address you configure when pairing. The installation owner controls the host, access, reverse proxy and backups. [Server setup](../README.md#start-with-docker-compose)

## Health data

On iPhone, Apple Health controls which categories and dates the app can read. On Android, Health Connect controls that access, with separate permissions for older data and background reads where supported. The companions calculate daily summaries on the phone. You can start a manual recent sync or history import from the companion. Android shows a review before a manual upload or history import. Automatic recent sync is opt-in and its timing depends on the operating system. Sleep-stage sharing is a separate choice. In the web app, Apple Health ZIP or XML imports are read in the browser. The app saves supported daily values to your journal and keeps existing values when they differ. [iPhone sync](../clients/ios/README.md#build-and-connect-an-iphone) · [Android sync](../clients/android/README.md#pair-and-sync)

## Stored copies

The installation keeps workouts, routines, journal entries and accepted health summaries in its SQLite database. Uploads using an individual device key retain their provider and device source. File imports and uploads using the older shared key are kept in the Journal. The phone saves pending device-key batches for retry and records where to resume an interrupted history import. It advances the saved date after the server confirms receipt. iPhone uses Keychain for the key and protected files excluded from device backups for the queue. Android encrypts the queue with a key protected by Android Keystore. [Health history](mobile-health.md#check-which-dates-arrived) · [Server storage](operations.md)

The browser stores sign-in state, preferences and some workout recovery data. If you prepare offline workouts, a separate passphrase protects an encrypted copy of routines, recent sets and queued edits. This copy can contain set notes. Daily journal notes, symptoms, measurements, health summaries and agent credentials stay outside it. Use **Remove offline copy** to clear that device’s workout copy. Server sign-out ends the web session separately. [Offline storage](operations.md#offline-workouts)

## Revocation, removal and backups

Change read permissions in Apple Health or Health Connect. Revoking a paired device in **Settings → Health devices** stops future uploads with its key. To remove its previously synced readings from Fitness Log, use **Remove synced readings** after revoking it. This keeps other sources, journal entries and the revoked device’s receipt history. Data on the phone, exported files and older backups are separate copies under your control. The owner can export the daily journal as JSON, workout sets as CSV, or create a private SQLite snapshot for a full restore. [Remove a device’s readings](mobile-health.md#remove-a-revoked-devices-readings) · [Backups and restore](../README.md#backups)

## Optional agent access

The owner chooses what each agent credential can read or change and can revoke it. Depending on the scopes, an agent can access workout plans and sets, meal check-ins, or manual weight and waist measurements. The supported tools exclude imported Apple Health and Health Connect readings and their metrics, symptoms, and private workout notes. The assistant provider may process the data that the tools return, even when the adapter runs on your own computer. [Agent scopes](agent-interface.md#credentials-and-local-setup)

For eventual native store distribution, the distributor would still need to choose the public policy URL and align the in-app disclosures with that policy.
