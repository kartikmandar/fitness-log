# Training progress

## Trend range

Use **Progress → Trend range** to see 4, 8, 12, or 26 weekly points ending in the week selected above the chart. The range applies to the overview, exercise charts, and the health charts opened from Progress. Weekly totals, side-by-side comparisons, and the session breakdown still describe the page’s selected week. Earlier weeks with no recorded value leave a gap in the chart.

## Workout days target

In **Settings → Progress targets**, enter an optional **Workout days per week** target from one to seven. **Progress → Workouts** shows the recorded days and how many count toward your current target. The current target applies as the reference when viewing past weeks too. Leave the field blank and save to clear the target.

A date counts once if it has saved sets in any slot, a legacy workout-done entry, or a saved rotation completion. Warm-up sets count as workout activity. A date with only a routine assignment, saved substitution, bike ride, or health reading does not contribute. A week with an explicit no-workout entry and no completed workout shows zero. A week without workout evidence stays blank.

During the current week, the selected total stops at today in the server’s reporting timezone. The caption compares the equivalent weekdays last week. The earlier bars display full weeks. When you select a past week, the comparison also uses both full weeks.

At `4f2c111`, authenticated Chrome at 320 CSS px and WebKit at 390 CSS px checked a Thursday comparison and a completed week. Both verified that target changes persist after a reload and clearing the target leaves workout records and other targets intact.

### Workouts by day

Select **Workouts** in the Progress overview to see the days of the selected week. **Logged** means the journal has saved sets, a legacy workout-done entry, or a rotation completion. For today and future dates the strip also shows your current plan, including explicit skips and rest days. A future **Rotation** day depends on which workouts you complete first. Past dates use the saved journal as their source.

Tap a date to open its workout. Future dates open the plan preview. If another date has an unsaved workout, the existing confirmation lets you keep the draft. [Hevy workout calendar](https://help.hevyapp.com/hc/en-us/articles/35380117933207-Track-Your-Workout-Consistency-with-the-Calendar-and-Streak-Features) · [openGym calendar markers](https://github.com/DuarteSantos8/openGym/blob/main/CHANGELOG.md)

At `d656f98`, authenticated Chrome at 320 CSS px and WebKit at 390 CSS px verified all seven touch targets, historical and future dates, keyboard focus in the destination workout, and draft retention after canceling. The checks kept the journal and plan revisions unchanged.

## Completed work sets

**Progress → Work sets** shows a count for each week. Recorded work, drop, and failure sets count. The session breakdown shows the journal date, the session label, the completed count, and any warm-ups excluded. A week with no structured sets has a blank count. A week with only recorded warm-ups has a count of zero. Older quick logs without structured sets can still appear in the workout-day chart.

## Workout time

Choose **Progress → Workout time** for the total recorded by completed timers and manually entered durations. The chart follows the selected trend range of 4, 8, 12, or 26 weeks. Open **Workout time by day** to see how many entries contributed and their combined elapsed time for each date. Paused time is excluded. Ending a timer after midnight still counts toward the date of the workout it started on. [Shared workout timer](training-programs.md#time-a-workout-across-devices) · [Add or correct workout time](training-programs.md#add-or-correct-workout-time)

The current week compares with the matching weekdays last week. Completed weeks compare all seven days. Weeks without a workout time entry leave a gap, and a recorded zero counts as zero. **Exercise progress** shows durations logged for individual sets. [Hevy weekly duration comparison](https://help.hevyapp.com/hc/en-us/articles/36956630666647-Hevy-App-Widgets-Explained-Setup-Features-and-How-to-Use-Them)

## Weight target

In **Settings → Progress targets**, enter an optional **Weight target** in the displayed unit and save. **Progress → Weight** shows it as a dashed line next to your weekly averages. A week with no weigh-ins stays blank. Leave the field blank and save to clear the line. The target follows your saved display units and is included in a full server backup. [Tracking preferences](operations.md#tracking-preferences)

Chrome and WebKit at phone widths verified kg and lb entry, a unit change while a target draft was open, a target save alongside a different target edited in another browser, and clearing the target. An open draft keeps its entry unit until it is saved or reloaded. The chart continued to use manual readings first and left the journal unchanged.

**Progress → Weight** also shows the previous week’s average and the change in your chosen unit. The current week uses days through today in the server’s reporting timezone and compares the same part of the previous week. Selecting a past week compares two full weeks. Each average uses the days with recorded weight, and the change appears when both periods have a reading. Open **Weigh-ins this week** to see the date, weight, and source of each value used. If a day has both a journal weight and a synced weight, the journal weight takes priority. [Hevy body measurement workflow](https://help.hevyapp.com/hc/en-us/articles/35385479603479-Body-Composition-Tracking-Measurements-and-Progress-Photos)

At `6961bb5`, Chrome at 320 CSS px and WebKit at 390 CSS px checked the cutoff after midnight in Europe/Rome, manual and synced weights for the same date, empty weeks, and metric and imperial display. Both browsers opened the daily readings and switched between the current week and full historical weeks without editing the journal.

## Food habits

In **Workouts → Daily check-in**, record how many meals included protein and how many included fruit or vegetables. In **Progress**, choose **Protein meals** or **Fruit & veg**. Each chart shows weekly averages and the number of days that contributed to the selected week. A recorded zero counts toward the average. Unlogged days are excluded and a week with no counts leaves a gap. The cards use the existing journal entries, including entries imported from a backup.

Use **Settings → Progress targets** to add either optional reference line, from one to three meals per day. Leave a field blank to clear it. Hiding Food habits in **Tracking sections** also hides both charts. The meal entries and targets are stored with the owner’s data. A full database snapshot includes both. [Backups and recovery](operations.md#verify-recovery-into-an-independent-installation)

At `2aace20`, Chrome at 320 CSS px and Playwright WebKit at 390 CSS px checked the weekly gaps, measured zeroes, target lines and separate counts of recorded days. Chrome also cleared one target, changed food visibility, and simulated a preferences save from an older browser form. The save left both food targets intact.

## Work sets by muscle

**Progress → Work sets by muscle** compares the selected week with its previous week. The week in progress uses matching elapsed weekdays, so Monday through Wednesday is compared with Monday through Wednesday. Earlier weeks compare all seven days. The entries are grouped by their saved workout date across every workout slot on that date.

After selecting a completed week, use **Compare with** to choose another completed week with recorded sets. This lets you compare weeks from different routines or training locations, even if they are months apart. Both the muscle bars and the exercise breakdown use the chosen week. Select **Previous week** to return to the default. The comparison only reads the journal.

Each work, drop, or failure set counts once for each distinct primary muscle group assigned to the exercise. Equivalent labels share one group, so `lats` and `latissimus_dorsi` on the same exercise contribute once. A compound exercise can appear in more than one group. The coverage count still counts each logged set once. Tap a group to see which exercises contributed its sets. Exercises without supported primary-muscle metadata appear in **Unclassified**. These counts describe the saved exercise tags and sets. [Hevy sets per muscle group](https://help.hevyapp.com/hc/en-us/articles/44128140257431-How-Does-Sets-per-Muscle-Group-Work) · [openGym release notes](https://github.com/DuarteSantos8/openGym/releases/)

You can add primary muscles to your own exercises in **Library**. Saved changes apply to the exercise’s existing history and transfer with a routine plan export.

Open **Settings → Progress targets → Weekly targets by muscle** to choose a muscle group and enter a weekly work-set target. Choose another group to edit several targets before tapping **Save targets**. Clear a value and save to remove that target. **Progress → Work sets by muscle** shows your logged work sets against each full weekly target for the current reporting week. Earlier weeks show the logged counts and comparison. [StrengthLog weekly muscle goals](https://help.strengthlog.com/help-article/muscles-worked/)

## Personal bests

Choose an exercise, resistance and setup, and measurement in **Progress → Exercise progress**. A personal best uses an actual logged work set on or before the end of the selected week. Each record shows the date, session, and set number. A personal best can come from before the selected trend range.

Reps, duration, and distance compare sets with the same resistance, setup note, recorded load, and unit. The heaviest external load compares recorded loads with the same setup note and unit. Entries with an explicitly assisted exercise name or setup note keep the reps, duration, or distance record. For equal values, the earlier workout date takes precedence. These measurements follow the actual-record workflow described in Hevy’s product guide. [Hevy personal records and set records](https://help.hevyapp.com/hc/en-us/articles/35649367857175-Personal-Records-PRs-and-Set-Records-Explained-How-They-Work-in-the-Hevy-App)

## Weekly exercise totals

In **Progress → Exercise progress**, choose **Weekly reps**, **Weekly duration**, or **Weekly distance** when that measurement has been logged in the chart window. The bars sum the recorded work, drop, and failure sets across every session in each reporting week. They use the selected exercise, resistance, setup note, load, unit, and side. An exercise logged with two band grades or different weights has a separate total for each setup.

The caption shows how many sets contributed that measurement. For an exercise with both time and distance fields, a distance-only set contributes to distance and that week can still have a gap in its duration chart. Use **Best reps**, **Longest set**, or **Longest distance** to return to single-set results and their original records. [Hevy exercise charts](https://help.hevyapp.com/hc/en-us/articles/35382889578135-Exercise-Performance-Tracking-in-Library-Weight-Bodyweight-Cardio-and-Duration-Based-Exercises)

At `4daf55f`, Chrome at 320 CSS px and WebKit at 390 CSS px checked two workout slots recorded on one date, separate sides and band grades, and a distance-only week between two weeks with recorded time. The measurement control retained focus after switching charts, and both browsers left the journal unchanged.

## Weekly load volume

In **Progress → Exercise progress**, choose **Weekly load volume** for a supported external-load strength exercise. Each bar adds the recorded load multiplied by completed reps across work, drop, and failure sets for the selected setup and side. The current week uses sets through today in the server’s reporting timezone. Kilograms and pounds are combined and displayed as **kg·reps** or **lb·reps** according to your display units. A week with no qualifying sets stays blank. Sets recorded with zero external load contribute zero volume.

The chart uses the load as entered, including the entered weight for dumbbell sets. Warm-ups, assisted movements, bands, bodyweight movements, and sets without reps are excluded. Setup notes and recorded sides stay separate. [Hevy exercise charts](https://help.hevyapp.com/hc/en-us/articles/35382889578135-Exercise-Performance-Tracking-in-Library-Weight-Bodyweight-Cardio-and-Duration-Based-Exercises) · [Strong volume metrics](https://help.strongapp.io/article/226-focus-metric)

At `77223d3`, Chrome at 320 CSS px and WebKit at 390 CSS px checked mixed weights, separate setups and sides, an explicitly recorded zero, gaps, and the current-day cutoff. Switching between volume and estimated strength kept the chart controls focused. A saved display-unit change converted the chart without changing the saved workouts.

## See the sets behind an exercise chart

Select a week, exercise, side, setup, and measurement in **Progress → Exercise progress**. Open the disclosure below the chart to see its source sets for that week. Each row shows the workout date, session, and original set number. The disclosure pages longer lists with **Show more sets**.

Select a row to open its saved workout and jump to that set. Fitness Log checks the current journal before opening the workout. If the set changed on another device, the chart refreshes so you can choose from the current records. Leaving a workout date with unsaved edits uses the usual discard confirmation.

At `2ce30f1`, phone-width Chrome and WebKit chose a set from the second saved session on a date and focused the original set row. Both preserved an unsaved draft when the owner declined to leave it and when opening a set on the same date. A competing edit to the source set left the owner in Progress with refreshed values. The navigation made no journal writes.

Weekly totals and reps in reserve show every recorded set used in the calculation. Load volume shows each set’s original load and reps beside its contribution in your chosen display units. A best-set chart shows the sets that tie for that week’s best. Estimated 1RM shows the single source set for that week’s point. The all-time record through the selected week stays in the personal bests panel. [Hevy exercise charts and history](https://help.hevyapp.com/hc/en-us/articles/35382889578135-Exercise-Performance-Tracking-in-Library-Weight-Bodyweight-Cardio-and-Duration-Based-Exercises)

At `8eb67b9`, Chrome at 320 CSS px and WebKit at 390 CSS px checked two sessions on one date, mixed kg and lb loads, a recorded zero load, zero RIR, and a switch to an earlier reporting week. Both verified that the disclosure retained its open state on a trend-range change, keyboard focus moved to the first newly shown set, and the journal stayed intact.

## Estimated strength

In **Progress → Exercise progress**, choose **Estimated 1RM** for a supported external-load strength exercise. Select a setup and, when available, a side. The chart shows the highest estimate from an eligible set in each week. **Best estimate through this week** identifies the original load, repetitions, date, session, and set number. The app combines kg and lb entries for the same setup and displays the result in your preferred unit. The original set keeps its entered value and unit.

The estimate is available when any setup has a qualifying set for the selected side. It opens on a qualifying setup and keeps that choice separately from **Weekly load volume**.

The Epley calculation multiplies recorded load by `1 + reps / 30` for work sets of two to ten repetitions. A one-rep set uses the logged load. A weekly point requires at least one eligible set. Bodyweight, added weight on a bodyweight exercise, bands, assistance, warm-ups, and timed sets stay in their existing measurement charts. The estimate uses the load as entered and completed reps only. Sets finished with reps in reserve can produce a lower estimate. Published validation using sets taken to failure found better accuracy with fewer repetitions. [Reynolds et al.](https://pubmed.ncbi.nlm.nih.gov/16937972/) · [Published comparison of Epley and other formulas](https://paulogentil.com/pdf/TREINO%20DE%20FOR%C3%87A/Avaliac%C3%A7%C3%A3o/Validation%20of%20Submaximal%20Prediction%20Equations%20for%20the%201RM%20Bench%20Press%20Test.pdf#page=4)

An authenticated fixture in Chrome at 320 CSS px and WebKit at 390 CSS px checked the mixed-unit results, blank weeks, separate setups and sides, and the original source set. Both browsers left the workout journal unchanged.

## Earlier sessions

On an exercise card in **Workouts**, choose **Earlier sessions** to see sets on dates before the selected workout. The dialog starts with the latest five sessions and keeps separate sessions on the same date distinct. **Show older sessions** loads the next group. Each row keeps the original set order, measurements, resistance or load, setup, and recorded effort. Closing the dialog returns to the current exercise without changing its draft. On a prepared device, the dialog uses the downloaded 56-day workout history and any sets saved locally. [Offline workouts](operations.md#offline-workouts) · [Hevy exercise history](https://help.hevyapp.com/hc/en-us/articles/35382889578135-Exercise-Performance-Tracking-in-Library-Weight-Bodyweight-Cardio-and-Duration-Based-Exercises)

At `6d8d8fc`, Chrome at 320 CSS px and Playwright WebKit at 390 CSS px opened the dialog with a set draft present, displayed two slots on the same past date, showed band setup, added load in pounds, warm-up and drop sets, and a recorded RIR of zero. The controls revealed earlier dates and returned focus without writing the draft. Chrome also reopened a prepared offline device, read the same earlier sets, and left the sync queue empty.

A blank new set can use **Use previous** to copy reps, time or distance and the associated resistance. A measured weight keeps its recorded unit. The reference matches the set's side, type and order among matching rows in the most recent session. Setup notes, effort and reps in reserve stay as entered. Edit the values to reflect what you completed, then choose **Save day** or **Save on this device**. [Hevy previous values](https://help.hevyapp.com/hc/en-us/articles/36011896355479-How-to-Use-Previous-Workout-Values-to-Improve-Performance-in-Hevy) · [openGym freestyle logging](https://opengym.ch/docs.html)

**Copy previous sets** applies the same matching rules to the empty rows in one exercise. It skips any row you have already saved, measured or edited with a new setup, note, effort or resistance. You can review the copied values before saving.

Saved band and bodyweight sets can include an additional measured load. Editing or recovering a workout keeps that recorded load and unit when the set retains its resistance type. Progression continues to group those sets by the measured load as well as the resistance and setup.

At `02b57ca`, Chrome at 320 CSS px checked right and left work, warm-up, kilograms and pounds, timed band work, and time with distance. A partly entered set kept its values. WebKit at 390 CSS px copied a timed Band 4 set with the server stopped. After saving on the device and restarting the browser, it recovered the encrypted queue and applied one upload on reconnect. Both kept the prior workout and current routine plan.

## Set notes

Open **Setup** on a workout set and type an observation in **Set note**. Log reps, time, or distance on that row and choose **Save day**. A saved note appears under the set and in **Earlier sessions**. Volume and personal bests use the recorded measurements and setup.

When training offline, choose **Save on this device** to keep the note in the encrypted workout copy. Unsaved note text stays in the open editor. Your journal backup and Fitness Log workout CSV can carry the saved note to another installation. [Workout CSV](workout-csv.md) · [Offline workouts](operations.md#offline-workouts)

At `c60565a`, phone-width Chrome and WebKit verified that a note lacking a measurement reopens the affected workout slot. Both saved a multiline note on the device, restarted with the server stopped, then synced it once after reconnecting. In Chrome, two notes on sets with identical measurements went to review. Keeping the server version preserved the latest owner note. Retrying the first upload returned its existing receipt.

## Left and right sets

Choose **Left** or **Right** on a workout set to record the result for that side. The **Side** control appears directly on single-side exercises and under **Setup** for other exercises. Add a row for each side when you want independent reps, time, load, or effort. Choose **Unspecified** to keep one entry without a side label. Each completed row contributes one set to the weekly totals.

The **Previous** line matches the selected side and set type, in order. Rep progression estimates use earlier results for the same side. **Progress → Exercise progress** offers a **Side** filter when you have logged sided work sets. It applies to the chart, recorded RIR, and personal bests. Choose **Side not logged** to review earlier results recorded without a side. JSON and Fitness Log CSV exports keep explicit side labels. [Workout CSV](workout-csv.md) · [Agent set logging](agent-interface.md)

At `e44f0fe`, authenticated Chrome at 320 CSS px and WebKit at 390 CSS px recovered two separately timed Side Plank drafts after reload, showed the corresponding weekly results, then recovered a local edit after a cold encrypted offline restart. Reconnecting synced the changed duration once and preserved both side labels. The same fixtures rejected a read and a label-removing edit from the previous offline protocol.

## Reps in reserve

In **Workouts**, enter the completed reps and open that set’s **Setup** controls. **Reps in reserve (RIR)** is your estimate of how many additional reps you could have completed at the end of the set. Enter a whole number from 0 to 10 or leave it blank. A 0 records an estimate of no additional reps. The app records RIR and perceived exertion (RPE) as separate entries and keeps both when supplied. [Reps-in-reserve validation study](https://pubmed.ncbi.nlm.nih.gov/26049792/)

In **Progress → Exercise progress**, choose **Reps in reserve** when the selected exercise and setup have RIR entries in the chart window. Each point averages work sets with a recorded RIR for that week and exact resistance, load, unit, and setup. Missing entries leave gaps and warm-ups are excluded. The detail shows how many sets contributed. Automatic progression and personal-best calculations use their existing measures.

## Health trends

Choose **Progress → All health metrics** to see a chart and the underlying weekly averages for the trend range. Pick a metric such as water, protein, or blood glucose. The **Synced health source** choice on Progress applies to the chart, with manual journal values first and a fallback for missing readings. Each average uses the days with recorded data. Zero is a reading, and a week without one leaves a gap. Hiding weight and waist in **Tracking sections** also hides those two metrics from the Progress picker. [Source details](mobile-health.md#select-a-source-as-the-owner)

## Verify the phone layout with disposable data

1. In a test installation, log Barbell Back Squat on the current reporting day. Use an external load and the setup note `High bar` for two work sets at 60 kg × 8 and 70 kg × 2 and a warm-up at 20 kg × 10. Add a work set at 80 kg × 3 with the setup note `Low bar`.
2. Open **Progress** at a 390 px viewport width. Select **Work sets**. Verify that the selected week shows three completed sets and that **Work sets by session this week** identifies the session and excludes the one warm-up. Check that the metric controls and provenance fit within the viewport.
3. In **Exercise progress**, choose Barbell Back Squat and the **60 kg · High bar** setup. Verify the 8-rep record and the heaviest load of 70 kg × 2. Check both source set numbers. Choose **80 kg · Low bar** and verify its separate 3-rep and 80 kg records.
4. Select an earlier week before the test set. Verify that the test records are absent.

```sh
node --test tests/progress-records.test.cjs
```
