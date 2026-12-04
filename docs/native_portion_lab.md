# Native application-time interval correction

This experiment uses synthetic data, not Wikipedia revision dates.
The disposable probe passed on MariaDB 11.8.10 on ports 3307 and 3308
on December 4, 2026: one original interval became three current intervals,
with four total system-time records and sixteen successful boundary checks
per run. See the raw `results/portion_probe_3307.json` and
`results/portion_probe_3308.json` files.

The persistent `wiki_portion_lab` table uses the same design. A fresh
bootstrap creates it automatically; existing installations with a
restricted loader must have an administrator run `sql/10_native_portion_lab.sql`
once. The bootstrap verifies the existing state without overwriting it.
The original Wikipedia and typo-correction tables are untouched.

## Reproduce and inspect

Open System History in the app. The independent synthetic demonstration
shows all four records and allows an application date to be queried from
both system-time viewpoints. At April 1, 2020, the old viewpoint returns
Original and the new viewpoint returns Corrected. At July 1, both return
no matching interval. The validity end is exclusive.

`sql/11_native_portion_queries.sql` is a read-only tutorial. Expected current
intervals: January 1–March 1 (Original), March 1–May 1 (Corrected), May 1–July 1
(Original). Expected history count: four, including the original unsplit
interval. The two final SQL queries should return Original and Corrected.
System timestamps depend on when the lab was installed.

The SQL statement performs splitting inside MariaDB; the Python code does
not construct the resulting intervals. The date ranges are application time;
the time when the correction ran is system time. The scratch probe uses a
unique table and requires CREATE/DROP only in an authorized experiment
schema. The app only needs read access to the persistent lab.

## Verified application evidence

The following screenshots were captured on December 4, 2026,
using the live MariaDB 11.8.10 installation.

![Native interval correction and system history](screenshots/08-native-portion-history.png)

![Exclusive validity end boundary](screenshots/09-native-portion-exclusive-end.png)

The expanded suite of 19 automated tests passed on both local
database instances, for 38 successful test executions.
