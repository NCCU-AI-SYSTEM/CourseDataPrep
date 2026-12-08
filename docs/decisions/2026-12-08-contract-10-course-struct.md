# 只建後端讀的資料：contract 第 10 版與 course_struct schema

- 日期：2026/12/08
- 狀態：已採用

## 背景

後端移除舊檢索路徑之後，`public.course_chunk`、`content_text` 與它的 BM25 索引、時段旗標欄位沒有人讀。
`contract.yaml` 的 `embed_model` 描述的仍是舊路徑的向量模型，實際用的模型寫在 `v4_embed_model`。
PostgreSQL schema 與契約鍵名帶版本號，版本號已經沒有對照的對象。

## 選項

1. 只刪沒人讀的建置步驟，鍵名與 schema 名稱不動。
2. 同時改鍵名與 schema 名稱，升到第 10 版，重建資料包。

## 決定

採用 2。契約只留一組 `embed_model`、`embed_dim`、`bm25_tokens`；schema `v4` 改名 `course_struct`，
和 `course_struct.db`、`prep.struct` 一致。不用 `course`，避免和 `public.course` 混淆。

## 功能上的後果

- 第 9 版的後端讀不了第 10 版的資料包，反過來也一樣。後端與資料包要一起換、一起退。
- 建置少了切塊向量與時段欄位兩步，資料包變小。
- scheduling_test 讀改名前的成品要設 `V4_PG_SCHEMA=v4`。
