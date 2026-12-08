# CourseDataPrep 文件

> 最後確認：2026/12/06，對照 `origin/main`（`bb39e1e`，PR #5 合併後）。
> 操作細節以本 repo 的英文 [README](../README.md) 為準；本文件是中文導讀，並說明這裡建的資料怎麼被後端的檢索使用。

每學期跑一次的資料準備：把課程爬蟲產出的 SQLite，轉成後端可以直接檢索的 PostgreSQL 資料包。

決策紀錄與理由見 [decisions/](decisions/README.md)。

---

## 摘要

正式環境的檢索（CourseLangChain `SEARCH_BACKEND=v4`）用的結構化欄位、上課時段、評量與 e5 向量，都在這裡的 `struct` 步驟建好，
後端執行時只負責查詢。舊檢索路徑（`SEARCH_BACKEND=legacy`）用的 BM25 欄位與切塊向量也在這裡建。

| 項目 | 內容 |
|---|---|
| 輸入 | NCCUCourse 爬下的 SQLite（115-1：`course` 表 3,650 列） |
| 輸出 | `data.sql.gz`（`public` 與 `v4` 兩個 schema）＋ `contract.yaml`（資料是什麼） |
| 規模 | 115-1：2,925 門課、28,634 個向量塊（英文 README 的 `prep.embed` 輸出；不同次建置會略有差異） |
| 時間 | 114-2 試跑，RTX 5080 上向量 115 秒、匯出 48 秒（英文 README，`ba958ec` 時量的）。整體時間要看 `--llm`：新學期要呼叫 LLM 補抽，當時 v4 步驟還在 scheduling_test 而且 114-2 有快取，不能當作現在的總時間 |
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
| `struct` | 執行 `prep.struct.gate`，建 `course_struct.db`（結構化欄位、上課時段、評量、評鑑面向、e5 向量），未過品質門檻就停 | 正式環境檢索（`SEARCH_BACKEND=v4`）用的資料 |
| `reset`、`pgloader`、`narrow` | 清空 → 把 SQLite 搬進 PostgreSQL → 把整數欄位從 `bigint` 縮回 `integer` | — |
| `migrate` | 套用 `init-scripts/`，寫入 `schema_meta` | 建 `content_text` 與 BM25 索引、`course_chunk` 表（只有舊路徑用） |
| `populate_time` | `time_raw`（如 `三234`）→ `sessions` jsonb、`weekdays`、`has_morning` 等旗標 | 舊路徑的時段條件用；v4 用 `v4` schema 自己的時段 |
| `embed` | 逐欄切塊、轉成向量寫進 `course_chunk` | 只有舊路徑（`SEARCH_BACKEND=legacy`）的向量檢索用 |
| `load_struct` | 把 `course_struct.db` 載入 `v4` schema | — |
| `check` | 契約不符、有課沒有向量、`v4` 的三句 SQL smoke 沒有結果，就擋下 | 防止檢索悄悄退化 |
| `dump`、`manifest` | 輸出 `data.sql.gz`，記錄每個檔案的 sha256、筆數、各步驟耗時、用到的模型與裝置 | — |

```sh
docker compose up -d postgres
uv sync
uv run python -m prep.release build --source <爬蟲>.db            # 建置並檢查
uv run python -m prep.release build --source <爬蟲>.db --promote  # 並設為正式版本
uv run python -m prep.release build --source <爬蟲>.db --llm off --skip-aspects   # 不呼叫 LLM
uv run python -m prep.release build --from embed                  # 從中斷的步驟繼續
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
這裡列出在本 repo 做的決定與理由。正式環境的檢索看 v4 那條路，見下面的 prep.struct 一節。
下面前四項建在 `public` schema，只影響舊路徑（`SEARCH_BACKEND=legacy`）的檢索。legacy 是後端程式的預設值，
正式環境設成 v4，legacy 只在手動回滾時用到。`public.course` 本身在 v4 下仍給課程詳情與排課讀取。

### 字面比對（BM25）用哪些欄位

`init-scripts/03-schema.sql` 把課名、英文課名、老師、目標、簡介、進度、評量、書目組成 `content_text`，
建 `USING bm25 (pk, (content_text::pdb.jieba))` 索引。

- 欄位依實際存在的欄位組成。學校會新增大綱段落，爬蟲每個段落一個欄位；寫死欄位清單的話，缺任何一欄的學期就會壞掉。
- 刻意排除每門課都一樣的欄位：`teaching_approach`（3,568 門措辭相同）、`ai_policy`（1,058 門共用一句含 AI 的句子，會回答相反的查詢）、
  `detail_*`（評分樣板）。BM25 會依文件長度正規化，這些欄位會壓低真正有用的欄位。數字見 `03-schema.sql` 的註解。
- 老師名字要放。名字很短，不影響長度正規化，而且向量無法處理罕見的專有名詞。
- 另設代理鍵 `pk`。ParadeDB 的索引鍵必須唯一，但一門課屬於幾個類別就有幾列，`course.id` 不唯一。

### 向量怎麼切

`src/prep/chunk.py`：

- 模型 `BAAI/bge-base-zh-v1.5` 只讀 512 個 token，`schedule` 一欄的中位數就有 464 個，整門課一個向量時 82% 會被截斷。
- 所以五個欄位各自切塊（目標、簡介、每週進度、評量、書目），每塊 320 token、重疊 40。
- 切點優先順序：段落 → 換行 → `|`（爬蟲用來分隔大綱段落）→ 句號 → 分號 → 逗號，避免在中文詞中間切開。
- 每塊開頭重複課名、英文課名與老師，以及欄位名，單獨被找到時仍看得出是哪門課的哪一段。
- 完全沒有大綱的課也會有一塊（只有課名），確保能用課名找到。

### 刻意不建向量索引

`init-scripts/05-chunks.sql`：這個 ParadeDB 版本不開放 `hnsw.ef_search`，HNSW 掃描大約只回 40 列（約 12 門課），
而 BM25 那一路給 400 列，融合時兩邊嚴重不對等。循序掃描 28,634 個向量只要 43 ~ 108 毫秒，結果精確、
沒有上限，資料包還小 89MB。資料量大一個數量級時再重新評估。

### 時段結構化

`src/prep/populate_time.py` 與 `course_time.py` 把 `三234` 轉成
`[{"weekday": 3, "start_hour": 9, "end_hour": 12}]`，另外算出 `has_morning`、`has_noon`、`has_afternoon`、`has_evening`。
舊路徑的條件過濾（星期三下午、不要星期五，後端 `tools/constraints.py`）直接查這些欄位，不必在查詢時解析字串。
v4 的時段在 `course_struct.db` 另外解析，存在 `v4` schema。
這裡的解析器是後端那份的強化版，兩邊刻意不共用程式碼。

### prep.struct

`v4` schema 的資料由 `prep.struct.gate` 依序跑評鑑面向、結構化、執行期資料表、驗證四步建成，向量模型是
`intfloat/multilingual-e5-large-instruct`，BM25 用字元 n-gram（`char12`）。每一步讀寫什麼、
品質門檻的定義、與 scheduling_test v5.0 的差異，見英文 README 的 prep.struct 與 6b 兩節。

- 結構化補抽：規則抽不到的欄位（評分、每週進度、備註、先修）交給 `models.yaml` 的 `structured` 模型，
  答案存在 `data/struct/structured_cache/`（在 git 裡）。快取鍵含模型名稱，換模型會重抽快取沒有的部分。
- 評鑑面向：用 `models.yaml` 的 `aspects` 模型讀歷年教學評鑑留言，結果放 `ASPECTS_DIR`（預設 `out/aspects/<學期>`），
  不進 git。不同來源資料庫建出的面向檔不能混用。
- 別名只從評論與種子來，不從 jieba 來。

---

## 開發者指南

### 資料契約 `contract.yaml`

| 欄位 | 現值（第 9 版） | 說明 |
|---|---|---|
| `schema_version` | 9 | `init-scripts/` 或 `v4` schema 改了表結構就加一 |
| `embed_model` / `embed_dim` | `BAAI/bge-base-zh-v1.5` / 768 | 舊路徑（legacy）檢索的向量模型 |
| `course_year` / `course_semester` | 115 / 1 | 資料的學期 |
| `v4_embed_model` / `v4_embed_dim` | `intfloat/multilingual-e5-large-instruct` / 1024 | v4 的向量模型 |
| `v4_bm25_tokens` | `char12` | v4 的 BM25 用字元 n-gram |
| `sqlite_embed_model` | `BAAI/bge-m3` | 已棄用的 SQLite 路徑 |

要改就在這裡改，重跑 `migrate`、清向量、重跑 `embed`、重出資料包，再把檔案原樣複製到後端。不要在後端單獨編輯。
改的是 `v4_*` 欄位時，要從 `struct` 步驟整個重建（`prep.release build`），`load_struct` 也要重跑。
後端 CourseLangChain 的副本目前也是第 9 版。

資料預備用到的 LLM 寫在 `models.yaml`（`structured`、`aspects`，ollama 端點），向量模型只寫在 `contract.yaml`。

### 模組

| 模組 | 用途 |
|---|---|
| `prep.release` / `prep.releases` | 一鍵建置、版本資料夾、promote、rollback、manifest |
| `prep.struct.*` | 結構化資料預備，入口是 `prep.struct.gate` |
| `prep.migrate` | 套用 `init-scripts/`，建立 `schema_meta` |
| `prep.populate_time` / `course_time` | 上課時間 → 結構化欄位 |
| `prep.chunk` / `prep.embed` | 切塊與向量 |
| `prep.load_struct` | 把 `course_struct.db` 載入 `v4` schema，學期或向量模型與契約不符就拒絕 |
| `prep.check` | 出貨前檢查，含 `v4` 的三句 SQL smoke（統計、週三下午、個經） |
| `prep.contract` | 讀契約 |
| `prep.device` | 選向量計算的裝置，見下方注意事項 |
| `prep.build_sqlite` | 已棄用，舊的 SQLite/FAISS 路徑 |

### 測試

不用 pytest，每支單獨跑，必須用 `-m`：

```sh
uv run python -m tests.test_releases                  # 不需要資料庫
uv run python -m tests.test_device                    # 不需要 GPU
uv run python -m tests.test_struct_structured_rules       # tests/test_struct_*.py 都不需要資料庫
uv run python -m tests.test_load_struct                   # 不需要資料庫；設 DATABASE_URL 會再測載入
DATABASE_URL=postgresql://postgres:postgres@localhost:5433/scratch uv run python -m tests.test_check   # 會寫入 v4 schema，請指向測試用資料庫
```

### 注意事項

- 兩套 PostgreSQL 不衝突。本 repo 用 5433，後端預設用 5432（CourseLangChain 的 `POSTGRES_PORT`）。
- pgloader 會建表，重新載入前要先清空 `public`（`prep.release` 的 `reset` 步驟會做）。
- `narrow` 只能在 `migrate` 之前跑，否則會把 `course.pk` 等 `bigserial` 主鍵也縮成 `integer`。
- 裝置由 `EMBED_DEVICE` 決定，預設 `auto`：CUDA 可用而且可用 VRAM 至少 4 GB 才用 `cuda`，否則 `cpu`；
  `cuda`、`cpu` 可強制，不用 Apple 的 `mps`。`prep.release` 每次建置判斷一次，manifest 記下裝置、精度與原因。
- 預設會呼叫 LLM，需要 `models.yaml` 的 `base_url` 上有那兩個模型；沒有的話用 `--llm off --skip-aspects`，
  但新學期會停在品質門檻（見上方流程）。

### 已知問題

- 下載 embedding 模型遇到 401／`GatedRepoError`：模型需要在 Hugging Face 申請存取，設定 `HF_TOKEN`，
  或換成同維度、不需申請的模型（見英文 README 的 Troubleshooting）。

## 相關文件

- [英文 README](../README.md)：每一步的完整指令與輸出範例
- [課程檢索（CourseLangChain/docs/RETRIEVAL.md）](https://github.com/NCCU-AI-SYSTEM/CourseLangChain/blob/main/docs/RETRIEVAL.md)
- [後端設定與換資料包（CourseLangChain/docs/SETUP.md）](https://github.com/NCCU-AI-SYSTEM/CourseLangChain/blob/main/docs/SETUP.md)
