# v4 資料預備搬進本 repo

- 狀態：已採用
- 日期：2026/11/30

## 背景

`prep.release` 建成品時要靠研究 repo scheduling_test 的程式（用 `V4_REPO` 指定）。正式資料不應該依賴研究中的工作樹。

## 考慮過的選項

- 把資料預備併進後端 CourseLangChain：提出過，使用者決定本 repo 維持獨立。
- 把 scheduling_test v5.0（2dd2834）的資料預備搬到 `src/prep/v4/`，查詢端不搬。

## 決定

採用第二種。

- 這次搬移維持 schema 名稱 `v4` 與 contract 版本。
- 資料預備用到的 LLM 寫在 `models.yaml`；向量模型只寫在 `contract.yaml`；manifest 記下用了哪些模型。
- `EMBED_DEVICE=auto`：CUDA 可用而且可用 VRAM 至少 4 GB 才用 cuda（fp16），否則 cpu（fp32）；不用 mps。
- `--llm` 預設 on。結構化抽取快取進 git，快取鍵含模型。
- 來源在 commit、PR 與 manifest 一律寫 scheduling_test v5.0（2dd2834）。

## 功能上的後果

- 歷屆評鑑改成只連同一位老師，有評鑑的課比舊做法少。
- 評鑑面向放在不進 git 的 `ASPECTS_DIR`，不同來源資料庫建的不能混用。
- 新學期的大綱沒有快取，`--llm off` 時評分與每週進度達不到品質門檻。
- 和舊程式成品的比對詳見本地紀錄。

## 相關連結

- [#2](https://github.com/NCCU-AI-SYSTEM/CourseDataPrep/pull/2)
