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
| custom\_components/car\_keeper/const.py            |       52 |        0 |        0 |        0 |    100% |           |
| custom\_components/car\_keeper/coordinator.py      |       62 |        2 |       10 |        3 |     93% |95, 145-\>143, 147 |
| custom\_components/car\_keeper/diagnostics.py      |       10 |        0 |        0 |        0 |    100% |           |
| custom\_components/car\_keeper/document.py         |      274 |        1 |       92 |        3 |     99% |454-\>457, 683, 689-\>680 |
| custom\_components/car\_keeper/entity.py           |       76 |        7 |       20 |        1 |     88% |90, 148-153 |
| custom\_components/car\_keeper/events.py           |       18 |        0 |        0 |        0 |    100% |           |
| custom\_components/car\_keeper/frontend\_assets.py |       17 |        0 |        2 |        0 |    100% |           |
| custom\_components/car\_keeper/history.py          |       61 |        0 |       20 |        0 |    100% |           |
| custom\_components/car\_keeper/hk\_presets.py      |       82 |        5 |       16 |        2 |     93% |125, 130-131, 156-157 |
| custom\_components/car\_keeper/hk\_sync.py         |      328 |       13 |       86 |       10 |     94% |269, 346, 420, 436-437, 522, 554-555, 560-\>exit, 586, 619-621, 632-\>exit, 637-\>exit, 648, 654-\>652 |
| custom\_components/car\_keeper/home\_keeper.py     |      169 |        5 |       44 |        2 |     97% |161, 318, 336-338 |
| custom\_components/car\_keeper/import\_export.py   |      140 |        0 |       52 |        1 |     99% | 345-\>347 |
| custom\_components/car\_keeper/models.py           |      218 |        0 |       90 |        0 |    100% |           |
| custom\_components/car\_keeper/odometer.py         |      121 |        4 |       56 |        6 |     93% |84-86, 97-\>100, 124-\>123, 155-\>exit, 175-\>174, 189 |
| custom\_components/car\_keeper/presets.py          |       78 |        0 |       28 |        0 |    100% |           |
| custom\_components/car\_keeper/projections.py      |       61 |        0 |       16 |        0 |    100% |           |
| custom\_components/car\_keeper/readings.py         |      104 |        0 |       30 |        0 |    100% |           |
| custom\_components/car\_keeper/schedule.py         |      101 |        0 |       36 |        0 |    100% |           |
| custom\_components/car\_keeper/sensor.py           |       94 |        0 |       10 |        0 |    100% |           |
| custom\_components/car\_keeper/services.py         |      175 |        2 |       22 |        3 |     97% |354-\>356, 367, 409 |
| custom\_components/car\_keeper/store.py            |      191 |        3 |       28 |        5 |     96% |60-\>62, 109-\>exit, 118-119, 397-\>exit, 421-\>exit, 476 |
| custom\_components/car\_keeper/sync\_steps.py      |      180 |        0 |       76 |        2 |     99% |152-\>exit, 202-\>exit |
| custom\_components/car\_keeper/task\_plan.py       |      570 |        0 |      268 |        1 |     99% | 485-\>484 |
| custom\_components/car\_keeper/templates.py        |       57 |        0 |       22 |        0 |    100% |           |
| custom\_components/car\_keeper/todo.py             |       36 |        3 |        6 |        1 |     90% | 63, 68-69 |
| custom\_components/car\_keeper/units.py            |       30 |        0 |        6 |        0 |    100% |           |
| custom\_components/car\_keeper/websocket\_api.py   |       62 |       13 |        8 |        1 |     77% |87-94, 110-111, 132-149 |
| **TOTAL**                                          | **3752** |   **81** | **1096** |   **48** | **97%** |           |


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