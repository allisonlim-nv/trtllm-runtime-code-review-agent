# Rules and verification classification of the 62 v18 items (2026-11-23)

Single-pass judgment from the claims only (diffs not re-read); development data, not a result. Ids only, no claim text (claims stay in gt-private).

## A. existing linter (ruff/flake8) already flags it: 2 items (0 of the 11 Base-missed)

15727-CR-3493692895, 16609-CR-3662453757

## B. project-specific AST/regex lint rule: 6 items (1 of the 11 Base-missed)

21187-H05, 21187-H06, 22006-CR-4526044940, 21716-CR-4479017452, 21187-H01, 21187-CR-4409827433

## C. lint needs a marker, convention or pinning test: 5 items (1 of the 11 Base-missed)

19045-CR-3985861564, 19045-CR-4007511952, 19045-CR-4010392047, 17532-H01, 19719-H02

## D. state, protocol, ordering or concurrency (formal model or property test): 24 items (7 of the 11 Base-missed)

21716-H01, 21716-H02, 21716-H06, 21716-CR-4479017458, 13872-H03, 13872-CR-3256042026, 13872-CR-3256042039, 13872-CR-3725500643, 15727-H07, 15727-CR-3493692854, 15727-CR-3493692874, 15727-CR-3493692880, 15727-CR-3493692891, 15727-CR-3753513580, 15727-CR-3739126920, 18437-CR-3901856244, 18437-CR-3902166651, 18437-CR-3902166665, 18437-CR-3902485786, 17708-CR-3784310408, 17030-CR-3760912650, 16609-CR-3662453741, 19719-H01, 18784-H01

## E. weak or missing test (mutation testing / runtime check): 8 items (0 of the 11 Base-missed)

20973-H03, 21976-H01, 17858-H01, 19794-H02, 21187-H02, 21798-H02, 19719-CR-4191331911, 16614-H01

## F. design or logic judgment, no mechanical check: 17 items (2 of the 11 Base-missed)

15727-H05, 16609-H01, 17030-CR-3760912605, 17030-H01, 17030-H02, 17030-H04, 17307-CR-3720166692, 17532-CR-3762895254, 17708-CR-3801946596, 19719-H04, 19719-H05, 20973-H01, 20973-H02, 21125-CR-4396768474, 21125-CR-4396768481, 21125-H01, 21798-H01
