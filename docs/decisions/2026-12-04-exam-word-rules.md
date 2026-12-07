# 評量條件裡的考字怎麼判

- 狀態：已採用
- 日期：2026/12/04

## 背景

`src/prep/v4/assessment.py` 的 `parse_query` 把句子裡任何一個考字當成考試。有考古題嗎、有參考書的課都被解成必須有小考、期中考、期末考。這個函式只有查詢端會用，三個 repo（scheduling_test、後端、本 repo）各有一份，要逐字相同。

## 考慮過的選項

- 黑名單：排除參考、考古、思考、考慮等詞。#3 先採用，之後發現考察、考核、考生、報考仍然漏掉。
- 白名單：只有考試、考卷，或緊接在觸發詞後的單獨一個考才算。#4 改用。

## 決定

- 考只在 考試／考卷（參考試題除外），或觸發詞後面的單獨一個考時代表全部考試。備考不算考試。
- 同一個觸發詞範圍內已經點名小考、期中考或期末考時，只取那一項。
- 期中、期末緊接在負向觸發詞前面時（中間至多一個字且不是標點），只代表那一項，例如期末不用考試只排除期末考。

## 理由與依據

研究題組 248 句、scheduling_test 上量測，使用快取的規劃結果。

- #3：MRR@10 0.894 到 0.917，nDCG@10 0.923 到 0.932（p = 0.49，不顯著），只有兩句改變，其中一句的修正在查詢端（[#3](https://github.com/NCCU-AI-SYSTEM/CourseDataPrep/pull/3)）。
- #4：248 句的解析結果與前 10 名都沒有改變，改動由 30 句單元測試覆蓋（[#4](https://github.com/NCCU-AI-SYSTEM/CourseDataPrep/pull/4)）。
- #5：248 句只有一句改變，從排除三種考試變成只排除期末考（[#5](https://github.com/NCCU-AI-SYSTEM/CourseDataPrep/pull/5)）。

## 後果與風險

- 建置流程沒有呼叫 `parse_query`，成品不用重建。
- 規則改動要同步到另外兩個 repo 的同名檔。
- 白名單沒涵蓋的說法會抽不到考試條件。

## 相關連結

- [#3](https://github.com/NCCU-AI-SYSTEM/CourseDataPrep/pull/3)、[#4](https://github.com/NCCU-AI-SYSTEM/CourseDataPrep/pull/4)、[#5](https://github.com/NCCU-AI-SYSTEM/CourseDataPrep/pull/5)
- `tests/test_v4_assessment_words.py`
