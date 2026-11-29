# Repository Coverage

[Full report](https://htmlpreview.github.io/?https://github.com/prestomation/ha-car-keeper/blob/python-coverage-comment-action-data/htmlcov/index.html)

| Name                                               |    Stmts |     Miss |   Branch |   BrPart |   Cover |   Missing |
|--------------------------------------------------- | -------: | -------: | -------: | -------: | ------: | --------: |
| custom\_components/car\_keeper/\_\_init\_\_.py     |       73 |        2 |        4 |        1 |     96% |124-\>129, 140-141 |
| custom\_components/car\_keeper/api\_surface.py     |       87 |        0 |        0 |        0 |    100% |           |
| custom\_components/car\_keeper/backend\_i18n.py    |       58 |        2 |       12 |        0 |     97% |     65-66 |
| custom\_components/car\_keeper/binary\_sensor.py   |       23 |        0 |        0 |        0 |    100% |           |
| custom\_components/car\_keeper/card.py             |       79 |       19 |       28 |        6 |     73% |59, 80-82, 84-85, 89, 102, 115, 122-135, 139, 159-160 |
| custom\_components/car\_keeper/card\_resource.py   |       29 |        0 |        2 |        0 |    100% |           |
| custom\_components/car\_keeper/config\_flow.py     |       36 |        0 |        6 |        0 |    100% |           |
| custom\_components/car\_keeper/const.py            |       51 |        0 |        0 |        0 |    100% |           |
| custom\_components/car\_keeper/coordinator.py      |       42 |        2 |        6 |        3 |     90% |66, 93-\>91, 95 |
| custom\_components/car\_keeper/diagnostics.py      |       10 |        0 |        0 |        0 |    100% |           |
| custom\_components/car\_keeper/entity.py           |       74 |        7 |       20 |        1 |     87% |83, 144-149 |
| custom\_components/car\_keeper/events.py           |       18 |        0 |        0 |        0 |    100% |           |
| custom\_components/car\_keeper/frontend\_assets.py |       17 |        0 |        2 |        0 |    100% |           |
| custom\_components/car\_keeper/history.py          |       33 |        0 |       12 |        0 |    100% |           |
| custom\_components/car\_keeper/hk\_presets.py      |       82 |        5 |       16 |        2 |     93% |125, 130-131, 156-157 |
| custom\_components/car\_keeper/hk\_sync.py         |      213 |       14 |       82 |       12 |     91% |133-\>exit, 171-173, 176, 217-223, 271-\>276, 276-\>269, 301, 316, 373, 388-389, 397-398, 414-\>exit, 425, 431-\>429 |
| custom\_components/car\_keeper/home\_keeper.py     |      147 |        5 |       38 |        2 |     96% |148, 274, 292-294 |
| custom\_components/car\_keeper/import\_export.py   |      139 |        0 |       52 |        1 |     99% | 337-\>339 |
| custom\_components/car\_keeper/models.py           |      202 |        1 |       84 |        1 |     99% |       437 |
| custom\_components/car\_keeper/odometer.py         |       73 |        7 |       32 |        7 |     85% |53-55, 60-\>63, 64-65, 83-\>81, 90, 92-\>91, 104 |
| custom\_components/car\_keeper/presets.py          |       78 |        0 |       28 |        0 |    100% |           |
| custom\_components/car\_keeper/projections.py      |       48 |        0 |        8 |        1 |     98% | 122-\>121 |
| custom\_components/car\_keeper/readings.py         |       89 |        0 |       26 |        0 |    100% |           |
| custom\_components/car\_keeper/schedule.py         |       95 |        0 |       34 |        0 |    100% |           |
| custom\_components/car\_keeper/sensor.py           |       93 |        0 |       10 |        0 |    100% |           |
| custom\_components/car\_keeper/services.py         |      176 |        2 |       22 |        3 |     97% |355-\>357, 368, 410 |
| custom\_components/car\_keeper/store.py            |      327 |       14 |      108 |       25 |     91% |80-\>82, 122-\>exit, 131-132, 242-\>245, 248, 252, 279, 286-\>277, 291-\>290, 314, 327, 474-475, 556-\>561, 558-\>561, 562, 567-\>569, 605-\>604, 620-\>exit, 630, 638, 643-\>650, 657-\>exit, 658-\>657, 659-\>658, 662, 678 |
| custom\_components/car\_keeper/task\_plan.py       |      222 |        0 |      114 |        1 |     99% | 362-\>361 |
| custom\_components/car\_keeper/templates.py        |       57 |        0 |       22 |        0 |    100% |           |
| custom\_components/car\_keeper/todo.py             |       38 |        3 |        6 |        1 |     91% | 63, 73-74 |
| custom\_components/car\_keeper/units.py            |       30 |        0 |        6 |        0 |    100% |           |
| custom\_components/car\_keeper/websocket\_api.py   |       62 |       13 |        8 |        1 |     77% |87-94, 110-111, 132-149 |
| **TOTAL**                                          | **2801** |   **96** |  **788** |   **68** | **95%** |           |


## Setup coverage badge

Below are examples of the badges you can use in your main branch `README` file.

### Direct image

[![Coverage badge](https://raw.githubusercontent.com/prestomation/ha-car-keeper/python-coverage-comment-action-data/badge.svg)](https://htmlpreview.github.io/?https://github.com/prestomation/ha-car-keeper/blob/python-coverage-comment-action-data/htmlcov/index.html)

This is the one to use if your repository is private or if you don't want to customize anything.

### [Shields.io](https://shields.io) Json Endpoint

[![Coverage badge](https://img.shields.io/endpoint?url=https://raw.githubusercontent.com/prestomation/ha-car-keeper/python-coverage-comment-action-data/endpoint.json)](https://htmlpreview.github.io/?https://github.com/prestomation/ha-car-keeper/blob/python-coverage-comment-action-data/htmlcov/index.html)

Using this one will allow you to [customize](https://shields.io/endpoint) the look of your badge.
It won't work with private repositories. It won't be refreshed more than once per five minutes.

### [Shields.io](https://shields.io) Dynamic Badge

[![Coverage badge](https://img.shields.io/badge/dynamic/json?color=brightgreen&label=coverage&query=%24.message&url=https%3A%2F%2Fraw.githubusercontent.com%2Fprestomation%2Fha-car-keeper%2Fpython-coverage-comment-action-data%2Fendpoint.json)](https://htmlpreview.github.io/?https://github.com/prestomation/ha-car-keeper/blob/python-coverage-comment-action-data/htmlcov/index.html)

This one will always be the same color. It won't work for private repos. I'm not even sure why we included it.

## What is that?

This branch is part of the
[python-coverage-comment-action](https://github.com/marketplace/actions/python-coverage-comment)
GitHub Action. All the files in this branch are automatically generated and may be
overwritten at any moment.