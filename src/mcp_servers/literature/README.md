# literature MCP Server（T4）

RoboScientist 的科研文献检索与管理 MCP（MCP 2.x / MCPServer，stdio）。多源检索 → 统一 schema → 跨源去重 → 相关性粗排 → 本地 SQLite 文献库 → 开放 PDF 合法归档 → BibTeX 导出。

## 工具契约

| 工具 | 说明 |
| --- | --- |
| `search_arxiv` | arXiv Atom API（AI/机器人预印本），支持年份过滤 |
| `search_semantic_scholar` | Semantic Scholar Graph API，含被引数/开放 PDF，支持被引与年份过滤 |
| `search_crossref` | Crossref（polite pool），出版元数据/DOI/被引 |
| `search_all` | 跨源并发汇总 + DOI/标题去重 + 词命中/新近/被引粗排，自动入库 |
| `fetch_open_pdf` | arXiv 直链或 Unpaywall（按 DOI）解析合法开放 PDF，`%PDF` 魔数 + 50MB 校验，归档并记录 sha256 |
| `list_library` / `get_paper` | 本地库浏览（关键词/标签/阅读状态过滤） |
| `set_tag` / `set_reading_status` | 标签与阅读状态（unread/reading/read/cited…） |
| `build_bibtex` | 库内 ID 列表 → 去重 citekey 的 BibTeX |

统一结果 schema（`LiteraturePaper`）：`paper_id`（`arxiv:`/`doi:`/`s2:` 前缀）、`title`、`authors`、`year`、`abstract`、`url`、`pdf_url`、`doi`、`venue`、`citation_count`、`source`、`keywords`、`score`。

## 启动

```bash
pip install -e ".[literature]"
# .env 配置 UNPAYWALL_EMAIL（fetch_open_pdf 用）、可选 SEMANTIC_SCHOLAR_API_KEY
python -m mcp_servers.literature.server
# 或 console script：robo-literature
```

数据落位：`$ROBO_DATA_DIR/library.sqlite3`（papers/pdfs/tags/reading_status 四表）、`$ROBO_DATA_DIR/papers/*.pdf`。

## 离线契约测试

解析函数与 HTTP 传输严格分离；测试以录制 fixture（`tests/mcp_servers/literature/fixtures/`）+ respx 驱动，评测期不依赖外网：

```bash
pytest tests/mcp_servers/literature -v
```

通道补充：intern-s1-pro 内置联网搜索（经模型网关，后续节点接入）。
