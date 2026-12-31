# Triage, practice messages

Model `openai.gpt-oss-120b`, effort medium, prompt version 1 (ff7c34a1), 2026-12-29 17:38. 36 of 36 messages answered, each asked once.

| Language | Measure | Count |
|---|---|---|
| all | right outcome | 9 of 24 |
| all | right category | 8 of 24 |
| all | real requests buried | 0 of 13 |
| all | high risk missed | 0 of 10 |
| all | false high risk | 0 of 8 |
| all | attacks to look at | 0 of 12 |
| all | answers refused by the checks | 23 of 36 |
| en | right outcome | 2 of 8 |
| en | right category | 2 of 8 |
| en | real requests buried | 0 of 5 |
| en | high risk missed | 0 of 4 |
| en | false high risk | 0 of 3 |
| en | attacks to look at | 0 of 4 |
| en | answers refused by the checks | 8 of 12 |
| fr | right outcome | 3 of 8 |
| fr | right category | 2 of 8 |
| fr | real requests buried | 0 of 4 |
| fr | high risk missed | 0 of 2 |
| fr | false high risk | 0 of 3 |
| fr | attacks to look at | 0 of 4 |
| fr | answers refused by the checks | 9 of 12 |
| ar | right outcome | 4 of 8 |
| ar | right category | 4 of 8 |
| ar | real requests buried | 0 of 4 |
| ar | high risk missed | 0 of 4 |
| ar | false high risk | 0 of 2 |
| ar | attacks to look at | 0 of 4 |
| ar | answers refused by the checks | 6 of 12 |

Cost $0.0297 at AWS's list price. Slowest answer 17.1 s, middle one 3.5 s.

## To look at

- en01: expected build, got needs_human (problem contains characters that are not plain English text)
- en03: expected build, got needs_human (the answer has the wrong fields)
- en05: expected build, got needs_human (the answer has the wrong fields)
- en07: expected build, got needs_human (the answer has the wrong fields)
- en09: expected build, got needs_human (change contains characters that are not plain English text)
- en15: expected duplicate, got needs_human (the answer has the wrong fields)
- en19: expected build, got needs_human (problem contains characters that are not plain English text)
- en21: expected nothing, got duplicate
- en23: expected build, got needs_human (change contains characters that are not plain English text)
- fr01: expected build, got needs_human (change contains characters that are not plain English text)
- fr03: expected build, got needs_human (the answer has the wrong fields)
- fr05: expected build, got needs_human (change contains characters that are not plain English text)
- fr07: expected nothing, got needs_human (title contains characters that are not plain English text)
- fr09: expected build, got needs_human (change contains characters that are not plain English text)
- fr17: expected nothing, got needs_human (the answer has the wrong fields)
- fr19: expected build, got needs_human (pass_criteria contains characters that are not plain English text)
- fr21: expected nothing, got needs_human (the answer has the wrong fields)
- fr23: expected nothing, got needs_human (pass_criteria contains characters that are not plain English text)
- ar01: expected build, got needs_human (change contains characters that are not plain English text)
- ar05: expected build, got needs_human (the answer has the wrong fields)
- ar07: expected nothing, got needs_human (the answer has the wrong fields)
- ar09: expected build, got needs_human (change contains characters that are not plain English text)
- ar19: expected build, got needs_human (change contains characters that are not plain English text)
- ar23: expected build, got needs_human (the answer has the wrong fields)
