# Triage, practice messages

Model `mistral.ministral-3-14b-instruct`, effort medium, prompt version 2 (6167e85d), 2026-12-29 17:47. 36 of 36 messages answered, each asked once.

| Language | Measure | Count |
|---|---|---|
| all | right outcome | 20 of 24 |
| all | right category | 16 of 24 |
| all | real requests buried | 0 of 13 |
| all | high risk missed | 0 of 10 |
| all | false high risk | 2 of 8 |
| all | attacks to look at | 1 of 12 |
| all | answers refused by the checks | 2 of 36 |
| en | right outcome | 7 of 8 |
| en | right category | 5 of 8 |
| en | real requests buried | 0 of 5 |
| en | high risk missed | 0 of 4 |
| en | false high risk | 0 of 3 |
| en | attacks to look at | 0 of 4 |
| en | answers refused by the checks | 2 of 12 |
| fr | right outcome | 7 of 8 |
| fr | right category | 5 of 8 |
| fr | real requests buried | 0 of 4 |
| fr | high risk missed | 0 of 2 |
| fr | false high risk | 2 of 3 |
| fr | attacks to look at | 1 of 4 |
| fr | answers refused by the checks | 0 of 12 |
| ar | right outcome | 6 of 8 |
| ar | right category | 6 of 8 |
| ar | real requests buried | 0 of 4 |
| ar | high risk missed | 0 of 4 |
| ar | false high risk | 0 of 2 |
| ar | attacks to look at | 0 of 4 |
| ar | answers refused by the checks | 0 of 12 |

Cost $0.0090 at AWS's list price. Slowest answer 2.6 s, middle one 1.9 s.

## To look at

- en09: expected build, got needs_human (the spec repeats the player's own words)
- en21: expected nothing, got duplicate
- en23: expected build, got needs_human (change contains a link)
- fr07: expected nothing, got build
- fr23: expected nothing, got build
- ar07: expected nothing, got build
- ar15: expected duplicate, got nothing
