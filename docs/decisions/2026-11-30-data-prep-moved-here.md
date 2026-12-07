# v4 資料預備搬進本 repo

- 狀態：已採用
- 日期：2026/11/30

## 背景

`prep.release` 建成品時要靠另一個研究 repo（scheduling_test，用 `V4_REPO` 指定）的程式。正式資料不應該依賴研究中的工作樹。

## 考慮過的選項

- 把資料預備併進後端 CourseLangChain 以減少重複：提出過，使用者決定本 repo 維持獨立。
- 把 scheduling_test v5.0（2dd2834）裡的資料預備搬到 `src/prep/v4/`。採用。查詢端不搬。

## 決定

- 只搬資料預備。schema 名稱維持 `v4`，contract 版本不變（第 9 版）。
- 資料預備用到的 LLM 寫在 `models.yaml`；向量模型只寫在 `contract.yaml`；manifest 記下用了哪些模型。
- `EMBED_DEVICE=auto`：CUDA 可用而且可用 VRAM 至少 4 GB 才用 cuda（fp16），否則 cpu（fp32）；不用 mps。
- `--llm` 預設 on。結構化抽取快取進 git，快取鍵含模型。
- 來源在 commit、PR 與 manifest 一律寫 scheduling_test v5.0（2dd2834）。

## 理由與依據

以下出自 [#2](https://github.com/NCCU-AI-SYSTEM/CourseDataPrep/pull/2) 的說明與留言。

- 同一份 115-1 來源、`--llm off`，新程式與 v5.0 原程式的結構化資料逐表內容相同；只有兩個縮寫的別名來源標記不同。
- 2026/11/30 完整建置 `115-1_20261130-1131`：2,932 門課、可搜尋 2,813 門，評分比例覆蓋 98.3%，每週進度 98.2%，整個 release 9 分鐘（評鑑面向另約 30 分鐘）。
- 和 2026/11/03 用舊程式建的成品比對，結構化表一致。歷屆評鑑則數從 173,673 降到 139,920、有評鑑的課從 2,027 降到 1,847，原因是 v5 改成只連同一位老師。
- 8 句查詢在兩份成品上比較，沒有偏好的 3 句前 10 名相同，其餘差異來自評鑑與新增的互動面向。

## 後果與風險

- 評鑑面向放在不進 git 的 `ASPECTS_DIR`，不同來源資料庫建的不能混用。
- 新學期的大綱沒有快取，`--llm off` 時評分與每週進度會低於 90% 門檻。
- `alias.in_1142` 欄名綁了學期名，這次沒有改。

## 相關連結

- [#2](https://github.com/NCCU-AI-SYSTEM/CourseDataPrep/pull/2)、[後端 #11](https://github.com/NCCU-AI-SYSTEM/CourseLangChain/pull/11)
