# CourseDataPrep 文件

> 最後確認：2026/12/08，對照拿掉舊檢索建置步驟、contract 第 10 版的變更。
> 操作細節以本 repo 的英文 [README](../README.md) 為準；本文件是中文導讀，並說明這裡建的資料怎麼被後端的檢索使用。

每學期跑一次的資料準備：把課程爬蟲產出的 SQLite，轉成後端可以直接檢索的 PostgreSQL 資料包。

決策紀錄與理由見 [decisions/](decisions/README.md)。

---

## 摘要

後端檢索（CourseLangChain `course_search/`）用的結構化欄位、上課時段、評量與 e5 向量，都在這裡的 `struct` 步驟建好，
後端執行時只負責查詢。

| 項目 | 內容 |
|---|---|
| 輸入 | NCCUCourse 爬下的 SQLite（115-1：`course` 表 3,650 列） |
| 輸出 | `data.sql.gz`（`public` 與 `course_struct` 兩個 schema）＋ `contract.yaml`（資料是什麼） |
| 時間 | 整體時間要看 `--llm`：新學期要呼叫 LLM 補抽，比重建已有快取的學期久很多 |
| 一個指令 | `prep.release build`：依序跑完全部步驟；檢查通過、而且加了 `--promote`（或之後跑 `prep.release promote`）才成為正式版本 |

最重要的設計是資料契約。`contract.yaml` 記下 embedding 模型、維度與學期，寫進資料庫隨資料一起交付；
後端啟動時比對，不一致就拒絕服務。兩邊用了不同的 embedding 模型時，檢索不會報錯，只會安靜地回傳無關的課。

## 在系統中的位置

```mermaid
flowchart LR
    NC["NCCUCourse<br/>課程爬蟲"] -->|"SQLite"| DP["CourseDataPrep<br/>建索引、出資料包"]
    DP -->|"data.sql.gz + contract.yaml"| BE["CourseLangChain<br/>後端與對話 agent"]
    PD["CoursePreferenceData（私有）<br/>志願序資料"] -->|"JSONL"| BE
    MM["nccu-moodle-mcp<br/>Moodle MCP server"] -->|"MCP"| BE
    BE -->|"SSE / REST"| FE["CourseLangChain-frontend<br/>網頁介面"]
    ALL["CourseLangChain-all<br/>部署"] -.->|"submodule"| BE
    ALL -.->|"submodule"| FE
    HS["hybrid-search-postgres-sample（私有）<br/>混合檢索 PoC"] -.->|"設計參考"| DP
    DP -.->|"course_struct.db<br/>供離線評估"| ST["scheduling_test<br/>檢索研究"]
    classDef here fill:#fde68a,stroke:#b45309,stroke-width:2px;
    class DP here;
```

結構化資料預備（`src/prep/struct/`）原本在 scheduling_test，2026/11/30 從其 tag `v5.0`（`2dd2834`）搬過來，
只搬資料預備；查詢端在 CourseLangChain 的 `course_search/`。現在建資料不再需要 scheduling_test。

---

## 流程

`prep.release build` 依序執行下列步驟（`src/prep/release.py` 的 `STEPS`），任何一步失敗就停在 `<名稱>.partial/`，
全部通過（含 `prep.check`）才算建好。建置時加 `--promote`，或建好後另跑 `prep.release promote <名稱>`，才會成為 `current`：

| 步驟 | 做什麼 | 與檢索的關係 |
|---|---|---|
| `struct` | 執行 `prep.struct.gate`，建 `course_struct.db`（結構化欄位、上課時段、評量、評鑑面向、e5 向量），未過品質門檻就停 | 後端檢索用的資料 |
| `reset`、`pgloader`、`narrow` | 清空 → 把 SQLite 搬進 PostgreSQL → 把整數欄位從 `bigint` 縮回 `integer` | — |
| `migrate` | 套用 `init-scripts/`（`time` 改名 `time_raw`、學期索引、擴充），寫入 `schema_meta` | 課程詳情與排課讀 `public.course` |
| `load_struct` | 把 `course_struct.db` 載入 `course_struct` schema | — |
| `check` | 契約不符、`course_struct` 缺表或缺索引、三句 SQL smoke 沒有結果，就擋下 | 防止檢索悄悄退化 |
| `dump`、`manifest` | 輸出 `data.sql.gz`，記錄每個檔案的 sha256、筆數、各步驟耗時、用到的模型與裝置 | — |

```sh
docker compose up -d postgres
uv sync
uv run python -m prep.release build --source <爬蟲>.db            # 建置並檢查
uv run python -m prep.release build --source <爬蟲>.db --promote  # 並設為正式版本
uv run python -m prep.release build --source <爬蟲>.db --llm off --skip-aspects   # 不呼叫 LLM
uv run python -m prep.release build --from load_struct            # 從中斷的步驟繼續
uv run python -m prep.release list                                # 列出版本，新的在前
uv run python -m prep.release promote <名稱>                      # 把 current 指到某一版
uv run python -m prep.release rollback                            # current 與 previous 對調
```

`--llm` 預設 `on`，會呼叫 `models.yaml` 的模型。`off` 只讀 `data/struct/structured_cache/` 的快取，
新學期的大綱不在快取裡，評分與每週進度的覆蓋率會低於 90% 門檻而停下
（115-1：`off` 為 89.9% 與 87.6%，`on` 為 98.3% 與 98.2%，英文 README）。`off` 適合重建快取已有答案的學期。

產出放在 `releases/<學期>_<時間>/`，除了資料包還有 `manifest.json`、`prepare_report.md`、`report.json`、
`course_struct.db`（各檔用途見英文 README 的 One command 一節）。`current` 與 `previous` 兩個連結指向正式版與上一版。
後端以 `ops.deploy` 換上新版本（見 CourseLangChain 的 [`docs/SETUP.md`](https://github.com/NCCU-AI-SYSTEM/CourseLangChain/blob/main/docs/SETUP.md)）。

---

## 決定檢索品質的設計

完整的檢索說明在 [CourseLangChain/docs/RETRIEVAL.md](https://github.com/NCCU-AI-SYSTEM/CourseLangChain/blob/main/docs/RETRIEVAL.md)。
這裡列出在本 repo 做的決定與理由。

### prep.struct

`course_struct` schema 的資料由 `prep.struct.gate` 依序跑評鑑面向、結構化、執行期資料表、驗證四步建成，向量模型是
`intfloat/multilingual-e5-large-instruct`，BM25 用字元 n-gram（`char12`）。每一步讀寫什麼、
品質門檻的定義、與 scheduling_test v5.0 的差異，見英文 README 的 prep.struct 與第 5 節。

- 結構化補抽：規則抽不到的欄位（評分、每週進度、備註、先修）交給 `models.yaml` 的 `structured` 模型，
  答案存在 `data/struct/structured_cache/`（在 git 裡）。快取鍵含模型名稱，換模型會重抽快取沒有的部分。
- 評鑑面向：用 `models.yaml` 的 `aspects` 模型讀歷年教學評鑑留言，結果放 `ASPECTS_DIR`（預設 `out/aspects/<學期>`），
  不進 git。不同來源資料庫建出的面向檔不能混用。
- 別名只從評論與種子來，不從 jieba 來。

---

## 開發者指南

### 資料契約 `contract.yaml`

| 欄位 | 現值（第 10 版） | 說明 |
|---|---|---|
| `schema_version` | 10 | `init-scripts/` 或 `course_struct` schema 改了表結構，或契約的鍵改了，就加一 |
| `embed_model` / `embed_dim` | `intfloat/multilingual-e5-large-instruct` / 1024 | 文件與查詢共用的向量模型 |
| `bm25_tokens` | `char12` | BM25 用字元 n-gram |
| `course_year` / `course_semester` | 115 / 1 | 資料的學期 |

要改就在這裡改，重建資料包（`prep.release build`），再把檔案原樣複製到後端。不要在後端單獨編輯。

資料預備用到的 LLM 寫在 `models.yaml`（`structured`、`aspects`，ollama 端點），向量模型只寫在 `contract.yaml`。

### 模組

| 模組 | 用途 |
|---|---|
| `prep.release` / `prep.releases` | 一鍵建置、版本資料夾、promote、rollback、manifest |
| `prep.struct.*` | 結構化資料預備，入口是 `prep.struct.gate` |
| `prep.migrate` | 套用 `init-scripts/`，建立 `schema_meta` |
| `prep.load_struct` | 把 `course_struct.db` 載入 `course_struct` schema，學期或向量模型與契約不符就拒絕 |
| `prep.check` | 出貨前檢查，含三句 SQL smoke（統計、週三下午、個經） |
| `prep.contract` | 讀契約 |
| `prep.device` | 選向量計算的裝置，見下方注意事項 |

### 測試

不用 pytest，每支單獨跑，必須用 `-m`：

```sh
uv run python -m tests.test_releases                  # 不需要資料庫
uv run python -m tests.test_contract                  # 不需要資料庫
uv run python -m tests.test_device                    # 不需要 GPU
uv run python -m tests.test_struct_structured_rules       # tests/test_struct_*.py 都不需要資料庫
uv run python -m tests.test_load_struct                   # 不需要資料庫；設 DATABASE_URL 會再測載入
DATABASE_URL=postgresql://postgres:postgres@localhost:5433/scratch uv run python -m tests.test_check   # 會寫入 course_struct schema，請指向測試用資料庫
```

### 注意事項

- 兩套 PostgreSQL 不衝突。本 repo 用 5433，後端預設用 5432（CourseLangChain 的 `POSTGRES_PORT`）。
- pgloader 會建表，重新載入前要先清空 `public`（`prep.release` 的 `reset` 步驟會做）。
- 裝置由 `EMBED_DEVICE` 決定，預設 `auto`：CUDA 可用而且可用 VRAM 至少 4 GB 才用 `cuda`，否則 `cpu`；
  `cuda`、`cpu` 可強制，不用 Apple 的 `mps`。`prep.release` 每次建置判斷一次，manifest 記下裝置、精度與原因。
- 預設會呼叫 LLM，需要 `models.yaml` 的 `base_url` 上有那兩個模型；沒有的話用 `--llm off --skip-aspects`，
  但新學期會停在品質門檻（見上方流程）。

### 已知問題

- 下載 embedding 模型遇到 401／`GatedRepoError`：模型需要在 Hugging Face 申請存取，設定 `HF_TOKEN`，
  後再建（見英文 README 的 Troubleshooting）。

## 相關文件

- [英文 README](../README.md)：每一步的完整指令與輸出範例
- [課程檢索（CourseLangChain/docs/RETRIEVAL.md）](https://github.com/NCCU-AI-SYSTEM/CourseLangChain/blob/main/docs/RETRIEVAL.md)
- [後端設定與換資料包（CourseLangChain/docs/SETUP.md）](https://github.com/NCCU-AI-SYSTEM/CourseLangChain/blob/main/docs/SETUP.md)
