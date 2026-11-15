# CourseDataPrep 文件

> 最後確認：2026-11-15，對照 `origin/main`（`6ea6d52`，PR #1 合併後）。
> 操作細節以本 repo 的英文 [README](../README.md) 為準；本文件是中文導讀，並說明這裡的設計如何決定課程檢索的品質。

每學期跑一次的**資料準備**：把課程爬蟲產出的 SQLite，轉成後端可以直接檢索的 PostgreSQL 資料包。

---

## 摘要

課程檢索能找到什麼，在這裡就決定了：哪些欄位拿來做字面比對、課程大綱怎麼切塊、用哪個模型轉成向量、
上課時間怎麼轉成可以查詢的結構。這些都在建資料時完成，後端執行時只負責查詢。

| 項目 | 內容 |
|---|---|
| 輸入 | NCCUCourse 爬下的 SQLite（115-1：3,650 列） |
| 輸出 | `data.sql.gz`（資料）＋ `contract.yaml`（資料是什麼） |
| 規模 | 115-1：約 2,925 門課、28,634 個向量塊（README 記錄；不同次建置會略有差異） |
| 時間 | 114-2 試跑，RTX 5080 共 3.5 分鐘，其中向量 115 秒 |
| 一個指令 | `prep.release build`：依序跑完全部步驟，檢查通過才會成為正式版本 |

**最重要的設計：資料契約。** `contract.yaml` 記下 embedding 模型、維度與學期，寫進資料庫隨資料一起交付；
後端啟動時比對，不一致就拒絕服務。因為兩邊用了不同的 embedding 模型時，**檢索不會報錯，只會安靜地回傳無關的課**，
這是最難察覺的一種錯。

## 在系統中的位置

```mermaid
flowchart LR
    NC["NCCUCourse<br/>課程爬蟲"] -->|"SQLite"| DP["CourseDataPrep<br/>建索引、出資料包"]
    DP -->|"data.sql.gz + contract.yaml"| BE["CourseLangChain<br/>後端與對話 agent"]
    PD["CoursePreferenceData<br/>志願序資料"] -->|"JSONL"| BE
    MM["nccu-moodle-mcp<br/>Moodle MCP server"] -->|"MCP"| BE
    BE -->|"SSE / REST"| FE["CourseLangChain-frontend<br/>網頁介面"]
    ALL["CourseLangChain-all<br/>部署整合與文件"] -.->|"submodule"| BE
    ALL -.->|"submodule"| FE
    HS["hybrid-search-postgres-sample<br/>混合檢索 PoC"] -.->|"設計參考"| DP
    ST["scheduling_test<br/>v4 檢索實驗（未在本機）"] -.->|"course_struct.db"| DP
    classDef here fill:#fde68a,stroke:#b45309,stroke-width:2px;
    class DP here;
```

---

## 流程

`prep.release build` 依序執行下列步驟（`src/prep/release.py` 的 `STEPS`），任何一步失敗就停在 `<名稱>.partial/`，
全部通過（含 `prep.check`）才會成為 `current`：

| 步驟 | 做什麼 | 與檢索的關係 |
|---|---|---|
| `v4` | 呼叫 `scheduling_test` 的 `prepare_semester` 產生 v4 資料 | 新一代檢索資料（後端尚未使用） |
| `reset`、`pgloader`、`narrow` | 清空 → 把 SQLite 搬進 PostgreSQL → 把整數欄位從 `bigint` 縮回 `integer` | — |
| `migrate` | 套用 `init-scripts/`，寫入 `schema_meta` | 建 `content_text` 與 BM25 索引、`course_chunk` 表 |
| `populate_time` | `time_raw`（如 `三234`）→ `sessions` jsonb、`weekdays`、`has_morning` 等旗標 | 時段條件過濾用 |
| `embed` | 逐欄切塊、轉成向量寫進 `course_chunk` | 向量檢索用 |
| `load_v4` | 把 v4 資料載入 `v4` schema | — |
| `check` | 契約不符或有課沒有向量就擋下 | 防止檢索悄悄退化 |
| `dump`、`manifest` | 輸出 `data.sql.gz`，記錄每個檔案的 sha256、筆數、各步驟耗時 | — |

```sh
docker compose up -d postgres
uv sync
uv run python -m prep.release build --source <爬蟲>.db            # 建置並檢查
uv run python -m prep.release build --source <爬蟲>.db --promote  # …並設為正式版本
uv run python -m prep.release build --from embed                  # 從中斷的步驟繼續
uv run python -m prep.release list | promote <名稱> | rollback
```

產出放在 `releases/<學期>_<時間>/`，`current` 與 `previous` 兩個連結指向正式版與上一版。
後端以 `ops.deploy` 換上新版本（見 CourseLangChain 的 `docs/SETUP.md`）。

---

## 決定檢索品質的設計

完整的檢索說明在 [CourseLangChain/docs/RETRIEVAL.md](https://github.com/NCCU-AI-SYSTEM/CourseLangChain/blob/main/docs/RETRIEVAL.md)。
這裡列出在本 repo 做的決定與理由。

### 字面比對（BM25）用哪些欄位

`init-scripts/03-schema.sql` 把課名、英文課名、老師、目標、簡介、進度、評量、書目組成 `content_text`，
建 `USING bm25 (pk, (content_text::pdb.jieba))` 索引。

- **欄位依實際存在的欄位組成。** 學校會新增大綱段落，爬蟲每個段落一個欄位；寫死欄位清單的話，缺任何一欄的學期就會壞掉。
- **刻意排除每門課都一樣的欄位**：`teaching_approach`（3,568 門措辭相同）、`ai_policy`（1,058 門共用一句含「AI」的句子，會回答相反的查詢）、
  `detail_*`（評分樣板）。BM25 會依文件長度正規化，這些欄位會壓低真正有用的欄位。
- **老師名字要放。** 名字很短，不影響長度正規化，而且向量無法處理罕見的專有名詞。
- **另設代理鍵 `pk`。** ParadeDB 的索引鍵必須唯一，但一門課屬於幾個類別就有幾列，`course.id` 不唯一。

### 向量怎麼切

`src/prep/chunk.py`：

- 模型 `BAAI/bge-base-zh-v1.5` 只讀 512 個 token，`schedule` 一欄的中位數就有 464 個，整門課一個向量時 82% 會被截斷。
- 所以**五個欄位各自切塊**（目標、簡介、每週進度、評量、書目），每塊 320 token、重疊 40。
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
後端的條件過濾（「星期三下午」「不要星期五」）直接查這些欄位，不必在查詢時解析字串。
這裡的解析器是後端那份的強化版，兩邊刻意不共用程式碼。

---

## 開發者指南

### 資料契約 `contract.yaml`

| 欄位 | 現值（第 9 版） | 說明 |
|---|---|---|
| `schema_version` | 9 | `init-scripts/` 改了表結構就加一 |
| `embed_model` / `embed_dim` | `BAAI/bge-base-zh-v1.5` / 768 | 現行檢索的向量模型 |
| `course_year` / `course_semester` | 115 / 1 | 資料的學期 |
| `v4_embed_model` / `v4_embed_dim` | `intfloat/multilingual-e5-large-instruct` / 1024 | v4 的向量模型 |
| `v4_bm25_tokens` | `char12` | v4 的 BM25 用字元 n-gram |
| `sqlite_embed_model` | `BAAI/bge-m3` | 已棄用的 SQLite 路徑 |

**要改就在這裡改**，重跑 `migrate`、清向量、重跑 `embed`、重出資料包，再把檔案原樣複製到後端。不要在後端單獨編輯。

### 模組

| 模組 | 用途 |
|---|---|
| `prep.release` / `prep.releases` | 一鍵建置、版本資料夾、promote、rollback、manifest |
| `prep.migrate` | 套用 `init-scripts/`，建立 `schema_meta` |
| `prep.populate_time` / `course_time` | 上課時間 → 結構化欄位 |
| `prep.chunk` / `prep.embed` | 切塊與向量 |
| `prep.load_v4` | 載入 `scheduling_test` 產生的 v4 資料 |
| `prep.check` | 出貨前檢查 |
| `prep.contract` / `prep.device` | 讀契約；選 `cuda` → `mps` → `cpu` |
| `prep.build_sqlite` | **已棄用**，舊的 SQLite/FAISS 路徑 |

### 測試

```sh
uv run python -m tests.test_releases                                   # 不需要資料庫
uv run python -m tests.test_load_v4                                    # 不需要資料庫；設 DATABASE_URL 會再測載入
DATABASE_URL=postgresql://... uv run python -m tests.test_check        # 會寫入 v4 schema，請指向測試用資料庫
```

### 注意事項

- **兩套 PostgreSQL 不衝突。** 本 repo 用 5433，後端執行時用 5432。
- **pgloader 會建表**，重新載入前要先清空 `public`（`prep.release` 的 `reset` 步驟會做）。
- **`narrow` 只能在 `migrate` 之前跑**，否則會把 `course.pk` 等 `bigserial` 主鍵也縮成 `integer`。
- **需要 `scheduling_test`**（另一個 repo，`V4_REPO=<路徑>`），v4 步驟才跑得起來。

### 已知問題

- **後端尚未使用 v4。** 後端的 `contract.yaml` 仍是第 8 版，執行中的資料庫也還沒有 `v4` schema。
- 下載 embedding 模型遇到 401／`GatedRepoError`：模型需要在 Hugging Face 申請存取，設定 `HF_TOKEN`，
  或換成同維度、不需申請的模型（見英文 README 的 Troubleshooting）。

## 相關文件

- [英文 README](../README.md)：每一步的完整指令與輸出範例
- [課程檢索（CourseLangChain/docs/RETRIEVAL.md）](https://github.com/NCCU-AI-SYSTEM/CourseLangChain/blob/main/docs/RETRIEVAL.md)
- [部署整合文件](https://github.com/NCCU-AI-SYSTEM/CourseLangChain-all/blob/main/docs/README.md)
