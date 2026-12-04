# Training programs and supersets

## Find a workout date

Open **Workouts → Calendar** for a month at a time. A filled dot marks a saved workout, an open circle marks a logged bike ride, and a diamond marks a scheduled routine on or after today. The calendar shows the routine name for the focused date. Future rotation dates stay flexible until you finish workouts in order. Choose a date to open it in Workouts, or choose **Latest logged** to jump to the most recent date with either activity. Future dates open as previews. The calendar uses the server reporting date and asks before leaving an entry with unsaved edits.

In the weekly strip, **Logged** indicates saved strength work on that date. **Done** marks a saved Quick Workout or a completed rotation session.

When the server’s reporting date changes, today’s workout and the current Progress week follow the new date. An open preview becomes editable when its date arrives. Earlier dates and weeks stay selected, and Fitness Log waits while you have unsaved changes or an open picker.

With a keyboard, use the arrows to move between dates, **Home** and **End** to move to the start or end of the week, and **Page Up** or **Page Down** to change the month. Hold **Shift** with either page key to move a year at a time. Press **Escape** to close the calendar and return to Workouts. [Hevy workout calendar](https://help.hevyapp.com/hc/en-us/articles/35380117933207-Track-Your-Workout-Consistency-with-the-Calendar-and-Streak-Features) · [WAI date picker keyboard pattern](https://www.w3.org/WAI/ARIA/apg/patterns/dialog-modal/examples/datepicker-dialog/)

At `1a78ab2`, authenticated Chrome at 320 CSS px and WebKit at 390 CSS px checked the date bounds, leap-year navigation, saved workout and ride markers, focus, and date changes with unsaved edits. Both picked a date with two saved workout sessions and switched to the intended session. The calendar updated while open after a second owner connection saved a workout. Date navigation produced no journal writes.

At `8addd7b`, both engines showed the scheduled and logged markers together, kept prior ride and workout markers, and distinguished date overrides, explicit skips, conditional rotations, and active program dates. Keyboard navigation preserved date focus, and opening a future preview left the journal unchanged.

## Build a routine

Tap **New routine** in **Workouts** or **Library** to open the routine builder. If the selected new routine is still missing a name or exercises, the shortcut reopens that draft. In **Library**, use **My routines** to edit a routine or **Exercises** to browse the full catalog.

At `8addd7b` and again at `efb4b68`, Chrome at 320 CSS px and WebKit at 390 CSS px both opened **New routine** from Workouts, selected an exercise from the catalog, and saved the new routine. Existing weekday assignments and the journal stayed intact.

In the builder, choose **Add exercise** next to the routine name. Search by exercise name, alias, equipment, or muscle, and filter by equipment group or difficulty. With an active equipment profile, check **Available at** and your profile name to limit the results to your gear. Custom exercises from the current draft are available in the picker. Each exercise can appear once in the routine. The picker returns you to the builder so you can keep adding or adjust the targets. Select **Save routine plan** to apply the draft and make it available on your other signed-in devices. [Equipment profiles](equipment-profiles.md) · [Hevy routine-building workflow](https://help.hevyapp.com/hc/en-us/articles/34953606698903-Build-a-Workout-Program-Create-Organize-Routines)

Enter **Rest (s)** beside an exercise to prescribe 0–600 seconds. An empty field uses the default and `0` skips rest for that exercise. In today's workout, **Start rest** beside the exercise uses its saved target. The **Seconds** field in the main rest timer remains your manual default. [Hevy per-exercise rest timer](https://help.hevyapp.com/hc/en-us/articles/35385404949143-Rest-Timer-Default-Rest-Timer-How-to-Add-Adjust-Volume-and-Sound)

At `1589285`, signed-in Chrome at 320 CSS px and WebKit at 390 CSS px rejected an out-of-range value, recovered an unfinished plan after reload, and preserved the distinction between blank and zero rest in a downloaded plan. Both ran the exercise rest timer, skipped a zero-rest interval, and kept the manual rest preference and synthetic journal intact.

Select **Detailed 3D only** in the exercise picker to find exercises with an authored model. The same filter is available in **Library → Exercises**, in Quick Workout, and in a prepared offline workout. If you want to play the detailed models offline, download the optional 3D pack while connected. [Demo coverage](catalog/README.md#detailed-3d-demo-coverage) · [Offline workout setup](operations.md#offline-workouts)

If an unfinished routine blocks the save, the builder opens that routine and focuses the field that needs attention. Your edits in the other routines stay in the draft while you fix it.

After reloading the same tab, open **Library → Resume draft** to keep editing. The browser keeps a draft for up to seven days in the same signed-in session. An explicit save applies the changes to the server. If another device changed the saved plan first, you can review or download the older draft and discard it when you are ready. Downloaded drafts contain the training plan and can include unfinished fields. Keep them private if they contain personal details.

### Plan resistance

Open **Planned resistance** below an exercise in the routine builder. Choose **Bodyweight**, **Weight** with kg or lb, or one of **Band 1–5**, then save the routine plan. Choose **No target** to remove a prescription. A weight of `0` is an explicit setting.

The upcoming workout shows the target and uses it to fill resistance on fresh planned set rows. Enter the reps, time, or distance you actually completed and adjust the resistance if you trained differently. A planned resistance appears in both the online workout and an updated offline copy. The routine plan export carries that prescription with the rest of the exercise targets. [openGym planned and historical defaults](https://github.com/DuarteSantos8/openGym/blob/main/CHANGELOG.md) · [Hevy routine and earlier workout values](https://help.hevyapp.com/hc/en-us/articles/34105442929943-Previous-Workout-Values-Vs-Routine-Values-How-to-Adjust-in-Settings)

At `959ea78`, Chrome at 320 CSS px and WebKit at 390 CSS px saved a Band 3 prescription and an explicit 0 lb prescription, then showed both in a future preview. After a cold browser restart with the server stopped, the prepared workout loaded both prescriptions. Recording and syncing 17.5 lb stored the performed value and kept the 0 lb prescription, the earlier sets, and the original schedule.

### Plan individual sets

Open **Per-set targets** below an exercise in the routine builder. Enter a rep or hold target and choose resistance for any numbered set. Blank fields inherit the exercise-level targets. In Workouts, each planned set shows its own target, and fresh rows use the planned resistance. Enter the reps, time, or distance you performed and adjust the recorded resistance as needed.

A newly logged result stays with its planned row when you skip an earlier set. Reopening the workout shows the earlier field blank, even after the routine removes its per-set targets. You can fill an earlier row and keep the original result and its note in place. The same row appears in Exercise Progress and survives offline sync and the Fitness Log CSV round trip. Older results that have no saved planned row continue to use their existing order.

**Intervals** follows the planned hold for each timed set, including paired rounds. Exercise-level progression suggestions apply to movements using exercise-level targets. Refresh **Offline workouts** while connected to use the latest per-set plan on that device. [openGym per-set planning](https://github.com/DuarteSantos8/openGym/releases/) · [Boostcamp program builder](https://www.boostcamp.app/features/program-builder)

Phone-width Chrome and WebKit verified saved and inherited values, future previews, 15- and 35-second interval phases, logging performed values, and an exact version 11 export and import. At `140f096`, Chrome also recovered five targets from the encrypted copy on a cold offline launch, then synced only the two performed sets explicitly saved by the fixture. The dense-plan check round-tripped 25,600 override rows in a 5,055,727-byte compact export. With the exercise catalog, the encrypted-state input measured 6,341,050 bytes before workout history.

At `6a105a8`, WebKit at 390 CSS pixels saved the second prescribed rep set and the second timed hold, reopened the workout with the preceding rows blank, and kept the positions after another save. Chrome at 320 CSS pixels verified the encrypted queue across two browser restarts with the HTTPS origin stopped. An independent online save filled the first planned row. Reconnecting resolved the different rows into one accepted update and preserved both values. The checks used disposable journals and verified that routine targets stayed the same.

### Copy a routine

In **Library → My routines**, select a routine and tap **Copy routine**. The builder opens a separate draft with the same exercises, superset links, rest times, interval timing, and progression targets. Enter a name, make your changes, and tap **Save routine plan**. The copy starts with no weekday, program, rotation, or date assignments. Existing workout history stays in the journal. [Hevy routine copies](https://help.hevyapp.com/hc/en-us/articles/35119576252951-Reset-Data-Duplicate-Exercise-Routines-and-Manual-Deletion) · [openGym planning](https://github.com/DuarteSantos8/openGym/blob/main/CHANGELOG.md#planning-and-library)

At `647efd9`, Chrome at 320 CSS px and WebKit at 390 CSS px edited the copy, reloaded the tab, resumed the same draft, and then saved it explicitly. Both verified that the other routines, assignments, and journal matched their initial values. A competing plan edit returned a conflict and left the draft available for review or download.

## Favorite exercises

In **Library → Exercises**, open **Details** for a movement and tap **Favorite**. Tap it again to remove the favorite. Built-in exercises and saved custom exercises can be added. The list belongs to your installation and is available on other signed-in devices.

Turn on **Favorites only** in the Library or exercise picker to use your list alongside search, equipment and difficulty filters. To use the list offline, open **Offline workouts** while connected and refresh the saved plan. The prepared copy can filter by those favorites when the server is unreachable. Make changes to the list in the connected Library. [openGym exercise picker](https://github.com/DuarteSantos8/openGym/releases) · [Calistree favorite exercises](https://calistree.com/app-updates/)

At `7df9e16`, Chrome at 320 CSS px and WebKit at 390 CSS px checked two favorites across signed-in tabs, combined filters in the Library and workout pickers, and verified focus after removing a favorite. After restarting the browser with the server stopped, the prepared workout still filtered by favorites. Entering sets left its sync queue empty until **Save on this device** queued the workout. The server journal and plan revisions stayed unchanged.

## Explore exercise variations

The exercise search accepts common spellings such as “pushups”, “regular pushups”, “pullups”, and “chinups” in the Library and workout pickers. Use the full variation name to narrow the results.

In **Library**, open an exercise’s **Details**. Where available, **Exercise variations** shows easier and harder versions alongside alternatives that use a similar movement or different equipment. Tap a variation to see its details and demo. Use **Back** to return to the previous exercise. To put a variation in a routine, select it separately with **Add exercise** in the routine builder.

Authenticated Chromium at 320 CSS px and WebKit at 390 CSS px checked the variation links, keyboard focus, and return to the original exercise. The live demo stayed mounted during a delayed catalog lookup. Both browsers recovered from an initial server error and verified an unfinished routine edit and saved journal through browsing.

At `6d8d8fc`, Chrome at 320 CSS px and Playwright WebKit at 390 CSS px added Bodyweight Squat through the alias “Air Squat” and added an unsaved custom exercise. Both checked focus return, duplicate filtering, and that saving the plan created the new routine and custom exercise in one write while preserving the previous schedule.

At `95d22dd`, Chrome at 320 and 390 CSS px checked the detailed demo filter in the routine and Quick Workout pickers. Tab and Space changed the filter, Escape returned focus, and reopening started unchecked. Combining it with equipment, difficulty, and availability kept the modeled Floor Push-Up in the results. Choosing an exercise edited the draft without a server write. Node tests also checked the prepared offline catalog. [Demo coverage](catalog/README.md#detailed-3d-demo-coverage)

## Schedule a supplemental routine

Save a routine in **Library** for the work you want to do alongside your primary workout. In **Settings → Supplemental routine**, choose that routine and the weekdays you want it to appear. Choose **Every day** for a daily checklist. The schedule starts on the installation’s current reporting date.

On an assigned date, the routine appears at the top of **Workouts**, including on strength rest days. Check the exercises you completed and choose **Save checklist** before closing or reloading the app. Each exercise shows the prescribed sets, reps or duration and the available form demo. Use the date picker to preview a future checklist or review and edit a saved one. Choosing another date prompts you before discarding unsaved checks. A saved checklist keeps the routine name and prescription as they were when you first saved it.

The checklist records which exercises you completed. Log measured sets and resistance in your primary workout as usual. Checklist saves are separate from strength logging, rotation completions and progress totals. Use the connected web app or a separately scoped agent credential for the checklist. The offline workspace covers primary workouts. Include supplemental schedules and saved checklists in a full SQLite backup. [Agent checklist access](agent-interface.md#supplemental-checklists) · [Full snapshot recovery](operations.md#verify-recovery-into-an-independent-installation)

## Log a one-off workout

Choose **Start quick workout** on a current or past date with no saved workout, including days that have a planned session. Search by exercise name, alias, equipment, or muscle. The picker offers recent exercises when the search is empty and supports the same equipment and difficulty filters as the routine builder. The active equipment profile filter is available when connected. Choose exercises in the order you want to train them. The usual set fields, timer, and previous values are available.

Use **Add exercise** as you train. **Save day** records exercises that have sets and shows the workout on the weekly calendar. The session keeps the original exercise names and order in history. If the tab reloads before you save, use **Resume draft** when that date’s saved workout is still the same. You can resume after a Health sync or a save on another date. If the same date’s workout has changed, you can review the draft in the recovery card. Choose **Save day** after resuming to record your changes.

If sets are already saved for the selected date’s weekday and there is no routine assigned, choose **Continue as quick workout** to add another exercise. This covers a one-off session started by an agent. The picker keeps the saved exercise order, and the draft keeps all recorded measurements. Choosing **Save day** saves the Quick Workout. Closing the picker leaves the saved workout as it was.

A prepared offline copy offers the same action for an unscheduled workout in its saved plan. Choose **Save on this device** to keep the extra sets and send them later with **Sync saved workouts**. Any other workout slots on that date keep their own sets. [Offline workouts](operations.md#offline-workouts)

Chromium at `b080ed0` and WebKit at `b90b205` checked the same app code at 390 CSS pixels. Both used the scoped agent endpoint to start two unscheduled workouts. On one date, cancelling the picker changed nothing, and a later explicit save appended Cycling with distance and time. On the other date, the encrypted copy saved while disconnected, recovered both exercises after a fresh browser process, and synced with one upload. The initial agent reps and the independently saved date stayed intact.

At `ec2120d`, WebKit at 390 CSS px resumed a draft after a save on another date and kept a draft available for review when the same date’s setup changed. Signing in again from another tab prevented the old tab from resuming the earlier session’s draft. A managed restore rejected a pending save and preserved the local draft. Signing out cleared the draft from that tab. The fixture used disposable journals and made zero workout writes from the browser.

New sets for exercises that use a band as their only resistance start at **Band 1**. Choose the band you used, or select **Weight** for measured band tension. Fitness Log keeps the saved choice on earlier sets and applies it to new rows you add to the same exercise. Older saved device plans can pick up the default with **Refresh saved plan**.

To start a Quick Workout without a connection, first prepare **Offline workouts** on this device. If you already prepared an older copy, connect once and choose **Refresh saved plan** to download the exercise catalog. Unlock your copy, choose **Start quick workout**, and use **Save on this device** after entering sets. Choose **Sync saved workouts** when you reconnect. Use the daily log’s JSON backup to transfer the exercise names, order, and Quick Workout label together. [Offline behavior and recovery](operations.md#offline-workouts)

## Repeat a saved workout today

Open a past date in the connected **Workouts** tab. If the date has more than one session, choose the one you want to repeat. **Repeat today** opens a Quick Workout with those exercises in order. **Previous** shows reference values from the latest earlier session for an exercise. The new set fields start blank, and **Save day** saves the sets you enter on today's date. The earlier session and routine plan keep their saved contents. [Hevy workout logging](https://help.hevyapp.com/hc/en-us/articles/35361530647959-How-to-Log-a-Workout-in-the-Hevy-App)

You can change the exercise list before saving or resume the draft after reloading the same tab. If another workout is already saved today, open **Today** to continue it. Resolve any open workout draft before starting another.

On an exercise with multiple set rows, **Copy previous sets** fills compatible blank rows from the latest earlier session. Fitness Log matches the side, set type and order. The copy keeps any current measurements, notes, setup and resistance edits and leaves the new values in the draft until you save. Use **Use previous** on an individual set to choose a row yourself.

In **Offline workouts**, open a saved date from the device copy, choose its session in **Routine**, then select **Repeat today**. Enter today's sets and choose **Save on this device** before closing. On reconnect, choose **Sync saved workouts**. This uses the same offline queue and conflict review as other device saves. [Offline workouts](operations.md#offline-workouts)

At `e7414e0`, authenticated Chrome at 320 CSS px and WebKit at 390 CSS px repeated the selected slot on a date with several sessions. Both kept a saved name for an archived timed exercise, showed historical sets alongside blank inputs, recovered the draft after reload, and saved only completed sets. The source session, today's existing note, and the routine plan stayed intact. Separate Chrome runs raced a workout saved in another slot and a rotation completion. Both preserved the competing entry and kept the repeat draft editable.

At `0ae8653`, both browsers verified the repeat flow again. The resistance labels and a full-length timer value fit on both phone widths. The quantity, resistance and Remove controls each measured at least 44 CSS px on those screens.

## Switch sessions on one date

When a date has several sessions, use **Workout session** in **Workouts** to switch between the day's saved sessions and its planned routine. Imported sessions can have weekday slot labels that group the sets within that date. Keep editing as you switch, then choose **Save day** to save sets for the date. **Settings → Workout logging → Strength session** also lets you deliberately log a routine from another weekday.

At `9716108`, authenticated Chrome at 320 CSS px and WebKit at 390 CSS px imported two sessions and switched repeatedly while both held unsaved edits. One save kept both sessions, and **Use workout as routine** copied only the selected session. Both browsers retained today's selected plan after another owner connection changed the same day's saved alternate. A separate reload resumed the active alternate and its edits while retaining the original Quick Workout order. Single-session days, blank dates, and future previews kept the selector hidden.

## Jump to an exercise

In a workout with at least two exercises, tap **Jump to exercise** and choose a movement. The button stays within reach while you scroll through the workout. The list follows the selected session in card order, including supersets, replacements and exercises added for that date. Choosing a movement opens its card in place and keeps your draft and timers. The same control works in future workout previews and in the prepared offline editor.

At `e5b9483`, Chrome at 320 CSS px and WebKit at 390 CSS px checked the future preview, the selected saved slot, and an exercise added to the current workout. Both sticky controls stayed tappable with an active rest timer. After a cold restart with the server stopped, the downloaded editor and stylesheet matched the archived files and jump navigation made no journal or routine writes.

## Add an exercise to a scheduled workout

Open a scheduled session in **Workouts** and choose **Add exercise**. Search or filter the library, then enter the sets you complete. **Save day** saves those sets with the selected date and workout slot. The reusable routine and other dates keep their original exercises. If you reload before saving, the workout draft in this tab can restore your exercise choices and sets. Choose **Remove exercise** to drop an unsaved addition.

At `b6ff8f2`, Chrome at 320 CSS px and WebKit at 390 CSS px recovered a blank Forearm Plank choice after a tab reload and then saved its timed set in the scheduled slot. Both added a Knee Push-Up from a prepared copy with the server stopped, reopened the encrypted copy after a cold restart, and retried a lost sync response with the same request body. The server kept one receipt and the routine stayed unchanged.

## Use a saved workout as a routine

Open the workout date in **Workouts** and choose **Use workout as routine**. If there are several sessions, use **Workout session** to choose the one to copy. The builder opens in **Library** with a new draft based on that session's saved exercises and order. The original workout keeps its sets and date.

The draft counts work, drop, and failure sets when present. A warm-up-only exercise uses its saved warm-up sets. It takes the first rep or duration value supported by the builder. If none fits, the reps target starts at the builder’s usual 10 and the optional duration field stays blank. Archived movements and duplicate records for an equivalent exercise are flagged for review. Edit the draft, choose **Save routine plan**, and assign it to the days you want to use it. [Hevy’s reusable workout workflow](https://help.hevyapp.com/hc/en-us/articles/35688036014231-Hevy-App-Social-Guide-Connect-Follow-and-Share-Your-Workouts)

At `8eed730`, authenticated Chrome at 320 CSS px and WebKit at 390 CSS px copied timed and weighted sets from the selected workout. The saved Quick Workout order and earlier journal entries were preserved. Both browsers checked alternate same-date slots, older exercise IDs and the complete suggested title in the builder. A competing routine save in Chrome left the draft available for review and preserved the server's newer plan and journal.

## Replace an exercise for one workout

Choose **Replace exercise** on a planned movement in **Workouts**. Curated **Easier**, **Alternative**, and **Harder** options appear first when the app has a variation with the same set measurements and the required gear matches your active equipment profile. You can also search the catalog by movement, muscle, or equipment. The replacement uses the planned set count, base target, and place in the superset. Its demo and previous values come from the replacement exercise. [Equipment profiles](equipment-profiles.md) · [Bodyweight progression reference](https://www.reddit.com/r/bodyweightfitness/wiki/kb/recommended_routine/#wiki_how_progressions_work)

Select **Save day** to keep the change for its workout date. The reusable routine remains available on other dates. You can resume an unfinished replacement from the workout draft in the same tab. **Undo replacement** restores the planned movement and keeps sets already recorded for either exercise under the movement performed.

You can also choose and undo a replacement in **Offline workouts**. Connect and choose **Refresh saved plan** once on the device so it has the current routine and can accept replacements. Choose **Save on this device** after editing, then **Sync saved workouts** when you reconnect. If the plan changed and the server cannot apply the replacement, choose **Discard replacement edits** to keep the sets you recorded. JSON journal backups retain replacement choices. CSV exports retain sets under their original exercise IDs. [Offline behavior and recovery](operations.md#offline-workouts) · [Hevy workout and routine workflow](https://help.hevyapp.com/hc/en-us/articles/38387296276375-Update-Routine-vs-Keep-Original-Routine)

Authenticated Chromium at 320 CSS px and WebKit at 390 CSS px checked the suggested choices for a floor push-up, including the active profile’s lack of a bench and an exercise already in the workout. In the packaged release, both opened the Incline Push-Up demo after choosing it with a bench in the profile. Both browsers recovered an unsaved replacement and set after reload. Saving kept the earlier set and reusable routine and applied the replacement only to the selected date.

An assistant connected to Fitness Log can propose a replacement for a dated workout. Open its review link or find it under **Library → Exercise swap proposals**. Check the date and both exercises, then choose **Apply exercise swap** or **Dismiss proposal**. Applying it keeps your routine targets and recorded sets. Choose **Open workout** to see the approved replacement in Workouts. Future dates show the updated plan in preview mode. If the scheduled workout or the previous replacement changes before approval, ask the assistant for a fresh proposal. [Agent proposal workflow](agent-interface.md#propose-an-exercise-swap-for-one-day)

At `3707884`, Chrome at 320 CSS px and WebKit at 390 CSS px returned to the exact proposal after sign-in, applied it once, and opened the dated preview with its `12 / 8 / 12` targets and `1:15` rest. Both checked that the next same weekday kept the original exercise, a conflicting proposal could be dismissed, and an unsaved set on the proposal date stopped approval while retaining the typed reps.

## Start from a template

In **Library**, open **Start from a template** and select a plan. **Bodyweight**, **Minimal equipment**, and **Full gym** each offer two full-body routines. **Push / Pull / Legs · Bodyweight + bands** offers three strength routines with a core exercise in each. It uses floor space and a long resistance band on a secure waist-height anchor.

Preview the routines, select **Add routines to draft**, and edit exercises and targets before choosing **Save routine plan**. The optional weekday checkbox fills open Monday and Thursday slots for full-body plans, or open Monday, Wednesday, and Friday slots for Push / Pull / Legs. You can also assign each routine yourself after adding it to the draft.

If a date change, training program, or rotation takes priority over those weekdays, the template shows a note next to the checkbox. The weekly assignments are used on dates that follow the weekly schedule.

## Schedule a program

In **Library**, create a training program and assign an existing routine or **Rest** to each weekday. Each program can have 1–16 calendar weeks, and an installation can save up to 20 reusable programs. Choose the starting Monday and select **Schedule program**, then **Save routine plan**. The editor shows the start and end dates and indicates when the program is scheduled, in progress, or finished.

One program can be scheduled at a time. Within its dates, unassigned days are rest days. Before and after the program, the recurring weekly plan applies. **Adjust schedule** in Workouts takes priority for a single date. Select **Use program schedule** to clear that date change during a program. Stopping or editing a program affects the plan and keeps logged sets on their original dates.

## Log a superset

In **Library → Routine builder**, select **Pair with next exercise** on the first member. Pairing successive members creates a group of three or more exercises. Use the routine's move buttons to change the order within a group or move a group past an adjacent exercise. Removing a member keeps the remaining exercises together when possible.

In **Workouts**, enter the first exercise's set and choose **Next** to focus the next unfinished exercise in that round. After completing the round, you can start the rest timer or go to the next round. The app keeps each exercise's sets, reps, resistance, and effort separate. Each round includes the exercises that still have a set at that position. Changing the routine later keeps saved sets in the journal. [Hevy superset workflow](https://help.hevyapp.com/hc/en-us/articles/35650286563095-The-Complete-Guide-to-Supersets-and-Smart-Superset-Scrolling) · [openGym release notes](https://github.com/DuarteSantos8/openGym/releases/)

In the guided set editor, the last exercise in each completed round supplies its rest target. If its target is empty, the rest button uses your manual default. A target of `0` hides the round's rest action.

## Time a workout across devices

Open today's session in **Workouts** and choose **Start workout timer**. Pause it for breaks you want to exclude, and use **End timer** to save the duration under that date and session. The last completed duration appears when you reopen the session. Saving sets, using rest timers, and running intervals have their own controls.

You can keep one workout timer running per installation. Open **Workouts** on a second signed-in device, and choose **Open workout** if that device is showing another session or date. The elapsed time uses the server clock and survives a reload. Start, pause, resume, and end require a server connection. When the current page loses its connection, it can still display time from the last confirmed state.

If the server's reply is lost, **Retry timer** sends the original change again. Reloading the same tab keeps the request available for up to 24 hours within the same sign-in and installation. Choose **Retry timer** to send it. If another device has already changed that timer again, check the current timer before deciding what to do next.

## Save one set during a workout

Enter measurements and choose **Save set** beside the row. This works for scheduled exercises, exercises already saved in a Quick Workout, and saved exercise replacements. Use **Save day** to save a new Quick Workout exercise or a change to an exercise replacement before saving more sets individually.

The row changes to **Saved** when the server confirms the result. Reopen Workouts on another signed-in device to see it. Other sets and day fields stay in the current draft. Use **Save day** for set notes, setup notes, and the rest of the entry.

If the connection drops before you see confirmation, choose **Retry set** on the row or at the top of Workouts after reopening the same tab. The request keeps the same identity, so a save that already reached the server counts once. When another device saved a different result in that position, Fitness Log keeps the values you typed available for review. Offline workouts use **Save on this device** to queue the workout for upload.

## Add or correct workout time

Choose a date in **Workouts**, then open **Workout time**. Use **Add duration** to enter a session you timed yourself, or **Edit** beside a saved duration to correct an overrun. Set the minutes and seconds and save. These entries contribute to the workout-time chart alongside completed timers. [Workout time in Progress](training-progress.md#workout-time)

If the server does not confirm the save, open **Workout time** for the same date in the same signed-in tab and choose **Retry save**. Fitness Log reuses the original request after closing the dialog or reloading, so a save that already reached the server counts once.

To exclude an accidental entry, clear **Include in workout time** and save. The entry stays visible for review and can be included again. Use **Use original time** to restore the number first recorded for that entry. [Hevy’s saved-duration workflow](https://help.hevyapp.com/hc/en-us/articles/34513981310615-How-to-I-adjust-duration-and-pause-a-workout)

## Rest between sets

After entering a set in **Workouts**, tap **Rest** beside that set to start the clock. It uses the exercise’s rest target or your saved default. Exercises with a zero-second target skip the action. In a superset, **Rest after round** becomes available when that round has all its results, even if you log the rounds out of order. The action starts the clock, and **Save day** or **Save on this device** saves the workout.

At `35af2e6`, Chrome at 320 CSS px and WebKit at 390 CSS px checked banded reps, a timed hold, zero-rest, and later rounds entered before earlier ones. A partially entered round stayed unavailable. Repeating an action for a round that had already started rest left the timer alone. WebKit also passed with prepared offline workouts and the server stopped. Starting rest left the journal and offline sync queue unchanged.

An ordinary **Rest timer** keeps its deadline or paused time when you reload the same workout in the same tab. This also works in **Offline workouts** after you unlock the copy again. The countdown stays with the same workout and reporting day. **Reset**, signing out, or explicitly locking the offline copy clears it. Rest timing stays in the browser and leaves the journal unchanged.

At `e5b9483`, WebKit started a newly entered 240-second countdown on the first tap or click. The result matched the entered duration and the active Pause label stayed stable while the displayed time advanced.

At `b3952fe`, Chrome at 320 CSS px and WebKit at 390 CSS px recovered a paused time, resumed it, and counted time elapsed across a reload. A separate tab started idle. Both browsers reopened an offline copy without a server connection, recovered the paused time after unlocking, and cleared it when the owner locked the copy. Neither browser wrote workouts during the check.

## Run timed intervals

In **Library → Routine builder**, set an optional **Target duration** of 1–600 seconds for each exercise that tracks time, including exercises that also track distance or weight. Enter a target to plan the same hold for each set of that exercise. Leave the field blank to use the routine or browser work time. Under **Interval timing**, choose **Use routine interval timing** to save a fallback work duration and a rest duration with the plan. [openGym per-exercise hold times](https://github.com/DuarteSantos8/openGym/blob/main/CHANGELOG.md)

Open the planned session and choose **Intervals**. The timer follows the saved order and set counts of timed exercises, including paired rounds. The saved rest target applies after each timed set that has another set after it. Enter `0` to move straight to the next set. **Fallback work seconds** and **Fallback rest seconds**, when shown, apply only to sets without an individual target. Change these fields before **Start intervals** to adjust that run. Routines without saved timing use the previous browser settings, starting at 30 seconds of work and 20 seconds of rest.

Use **Pause**, **Resume**, or **Skip phase** as needed. During a work interval, **Use elapsed time** copies the whole seconds already spent on that set into its empty duration field. Time spent paused is excluded, and the timer keeps its current state. **Go to set** opens the current exercise entry. You can also enter or edit a duration directly in the workout after the interval ends. Use **Save day** or **Save on this device** to record the set. [openGym timed exercise workflow](https://github.com/DuarteSantos8/openGym/blob/v1.4.5/CHANGELOG.md)

Select **Interval sounds** for brief tones when work, rest, or the end of the session is reached with the player open and visible. The sound option starts off on each page. [openGym interval workflow](https://github.com/DuarteSantos8/openGym/releases/tag/v1.4.5)

The browser keeps one interval session for the current reporting day. Reopen **Intervals** after reloading or unlocking a prepared offline session on the same origin. A running timer catches up to the current phase and a paused timer keeps its remaining time. The saved position only matches the same routine, date, timed exercise order, and planned hold times. Starting another timer replaces it. The browser stores timing and a workout fingerprint without exercise names or sets. **Reset**, signing out, or removing the offline copy clears the saved timer.

## Repeat routines in order

In **Library → Training rotation**, add up to 32 routine entries in the order you want, choose a start date, and apply the rotation before saving the routine plan. You can repeat a routine in several positions. After the last routine, the rotation returns to the first.

In **Workouts**, choose **Mark rotation complete** on today's planned session and select **Save day** when finished. One rotation completion can be saved per reporting date. Saving sets or marking an ordinary workout done leaves the same routine next. Dates you skip leave the same routine next too. One-off assignments and active multi-week programs take precedence over the rotation. Tomorrow's view previews whichever routine is currently next.

After reloading the same tab, **Resume** recovers a staged completion if the date, rotation, and planned session still match. If the date or plan changed or another tab already completed the session, you can still recover eligible sets for review. Select **Save day** to commit the recovered workout.

Changing the order or start date begins a new rotation. Stopping a rotation or removing one of its routines keeps its saved workouts and completion history. The journal's JSON backup includes completed occurrences, and the separate routine plan export carries the rotation order and start date.

## Get suggestions from previous sets

In **Library → Routine builder**, open **Progression** under a rep-based exercise and select **Suggest targets from previous sets**. Choose a rep range. If you want load suggestions, add the amount you can increase the recorded resistance by, in kg or lb. Turn the option off to return to the routine's fixed target.

Fitness Log reads the previous logged session for that exercise and compares regular work sets with the same resistance and setup. It adds a rep to the lowest set within your range. If the previous sets fall below the range, it suggests repeating the current resistance at the low end. When all the required sets meet the upper target, a matching configured load increment can bring the rep target back to the low end. For bodyweight, band, and known assisted movements the app keeps the same resistance. Incomplete or mixed previous work falls back to the low end of the range. Suggestions appear alongside previous sets and leave the log inputs empty until you enter what you actually did.

The rule is a configurable planning aid and you choose its targets and increment. The general rationale is progressive resistance training. [2026 ACSM position stand for healthy adults](https://pmc.ncbi.nlm.nih.gov/articles/PMC12965823/)

## Transfer and offline use

Open **Import or export a routine plan** in Library. Choose a file, review that file’s preview, then select **Use as draft** or **Replace open draft**. Choosing another file clears the previous preview. Select **Save routine plan** when you are ready to apply the draft.

Routine plan exports use version 11 when a set has its own target. Version 10 carries exercise-level resistance targets. Version 9 carries exercise-specific rest, including an explicit zero, and version 8 carries exercise-specific work durations. Plans with only exercise-level reps and set counts use version 7. The app imports versions 1–11. In **Offline workouts**, select **Refresh saved plan** while connected to bring plan changes to the device. Use **Save and mark rotation complete** to queue the completion alongside the sets. If another device changes the rotation before sync, you can discard the stale mark and keep the saved sets for sync. Plan editing and activation happen in the online Library.
