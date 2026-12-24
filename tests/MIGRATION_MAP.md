# 舊後端測試盤點與重寫對照表（`games/tests.py` → `tests/backend/`）

> 本文件逐一盤點舊 `games/tests.py`（共 43 個測試方法，2,176 行）之**每一個斷言項目**，並對照重寫後的新 pytest 測試 ID，確保 100% 無遺漏。待全部項目完成對應、且新測試覆蓋率 ≥ 舊基準與四大安全模組各 ≥ 90% 後，方刪除 `games/tests.py`。

## 覆蓋率基準與結果（記憶體 SQLite 實測）

| 模組 | 舊覆蓋率（Stmts/Miss） | 新覆蓋率（Stmts/Miss） | 門檻 | 結果 |
|---|---:|---:|---:|:---:|
| **整體 `games/`**（不含 migrations & tests.py） | **83%** (3390 / 585) | **87%** (3390 / 443) | ≥ 83% | PASS |
| `games/views.py` | **83%** (242 / 42) | **94%** (242 / 14) | ≥ 90% | PASS |
| `games/agent_policy.py` | **88%** (223 / 26) | **96%** (223 / 9) | ≥ 90% | PASS |
| `games/game_proposals.py` | **76%** (270 / 66) | **90%** (270 / 26) | ≥ 90% | PASS |
| `games/catalog.py` | **77%** (247 / 56) | **98%** (247 / 6) | ≥ 90% | PASS |
| 執行耗時 | 57.98s（43 tests） | **6.25s（251 tests）** | — | — |

---

## 斷言盤點與對應表（100% 對應完成）

### 1. `SiteTests`（L6–L28，4 個測試）

| # | 舊測試方法 | 行號 | 驗證內容 | 新測試 ID |
|---|---|---|---|---|
| 1.1 | `test_home` | L10–14 | `GET /` 回傳 200、`games_data` 含遊戲標題、HTML 含 `games-data` | `tests/backend/test_rating_access.py::test_home_renders_shell_with_games_data` |
| 1.2 | `test_database_api` | L15–17 | `GET /api/games/?q=測試&category=休閒趣味` 回傳篩選結果 | `tests/backend/test_rating_access.py::test_api_games_filters_by_query_and_category` |
| 1.3 | `test_blocked_guest` | L18–20 | 訪客存取 18+ `/games/<pk>/play/` 與 `/api/games/<pk>/access/` 皆回傳 403 | `tests/backend/test_rating_access.py::test_restricted_game_blocks_guest_across_all_three_gates` |
| 1.4 | `test_register_login` | L21–27 | 註冊成年會員 200 → 存取 18+ play 200 → 登出 → 錯密碼登入 400 | `tests/backend/test_auth.py::test_register_valid_member_succeeds_and_logs_in`, `test_logout_clears_session`, `test_login_wrong_password_returns_400`; `tests/backend/test_rating_access.py::test_restricted_game_allows_adult_member_across_all_three_gates` |

### 2. `AnalyticsTests`（L33–L76，6 個測試）

| # | 舊測試方法 | 行號 | 驗證內容 | 新測試 ID |
|---|---|---|---|---|
| 2.1 | `test_event_and_retry` | L38–43 | POST `/api/events/` 200、白名單過濾 `password`、同 payload 重試 200 `duplicate=True` 同 id 不重複寫入、同 `event_id` 異 `seq` 回傳 409 | `tests/backend/test_telemetry_events.py::test_receive_event_filters_allowlist_and_supports_idempotent_retry`, `test_receive_event_same_id_different_payload_returns_409` |
| 2.2 | `test_invalid_event` | L44–47 | 空 dict、`seq=True`、無時區時間、`visible_ms=-1`、`page_id='unknown'` 皆回傳 400 且未寫入 DB | `tests/backend/test_telemetry_events.py::test_receive_event_rejects_invalid_payloads_with_400` |
| 2.3 | `test_feedback` | L48–51 | POST `/api/feedback/` 正常寫入 200、空白 comment 回傳 400 | `tests/backend/test_feedback_export.py::test_receive_feedback_stores_valid_submission`, `test_receive_feedback_rejects_blank_or_nul_comment` |
| 2.4 | `test_csrf` | L52–56 | 開啟 CSRF 時無 token POST `/api/events/` 回傳 403、帶 `csrftoken` 回傳 200 | `tests/backend/test_telemetry_events.py::test_receive_event_enforces_csrf` |
| 2.5 | `test_dashboard` | L57–72 | 匿名 `/admin/dashboard/` 302；superuser 檢視儀表板 200、`total=1`、`duration=[15.0]`、`likes=1`；`/admin/` 302 → `/admin/dashboard/` 含 `ig-top-nav`；`/admin/games/uievent/add/` 403、清單 200 | `tests/backend/test_dashboard.py::test_dashboard_anonymous_redirects_to_login`, `test_dashboard_renders_metrics_and_empty_state`; `tests/backend/test_rbac_matrix.py::test_rbac_url_access_matrix`, `test_admin_root_redirect_destinations_by_role`; `tests/backend/test_admin_shell_isolation.py::test_superuser_sees_five_tabs_floating_ai_and_new_tab_frontend_link` |
| 2.6 | `test_empty_dashboard` | L73–75 | 空資料時 `/admin/dashboard/` 200 且 `total=0` | `tests/backend/test_dashboard.py::test_dashboard_renders_metrics_and_empty_state` |

### 3. `AdminAgentAndShellTests`（L99–L695，10 個測試）

| # | 舊測試方法 | 行號 | 驗證內容 | 新測試 ID |
|---|---|---|---|---|
| 3.1 | `test_shell_isolated_on_login_and_requires_staff_json` | L116–142 | `/admin/login/` 隔離；匿名 POST `chat`/`commit` 401；非 staff 會員 POST `chat`/`commit` 403 | `tests/backend/test_admin_shell_isolation.py::test_admin_login_and_popup_strictly_isolate_shell_and_ai`; `tests/backend/test_agent_router.py::test_agent_endpoints_return_401_for_anonymous_and_403_for_member` |
| 3.2 | `test_agent_csrf_and_method_enforcement` | L143–159 | `GET /admin/api/agent/chat/` 405；無 CSRF POST 403；帶 CSRF `/go 新增遊戲` 200 `fast_nav` | `tests/backend/test_agent_router.py::test_agent_chat_enforces_post_method_and_csrf` |
| 3.3 | `test_dashboard_filters_funnel_and_privacy_snapshots` | L160–217 | `?phase=peer_test&range=7d` 時間篩選、漏斗值、HTML 與 `export_summary` 去識別化與 PII 遮罩 | `tests/backend/test_dashboard.py::test_dashboard_filters_time_range_funnel_and_deidentifies_snapshots` |
| 3.4 | `test_agent1_nav_routes_allowlisted_and_no_forbidden_admin` | L218–230 | `/go 行為事件 原始紀錄` 回傳 `fast_nav` 含 `uievent/` 且無禁止路徑 | `tests/backend/test_agent_router.py::test_agent_fast_nav_routes_allowlisted_without_forbidden_admin_actions` |
| 3.5 | `test_agent2_context_scoping_and_cross_view_proposal` | L231–268 | 鎖定 `daily` 問倒讚觸發 `switch_view`；無效 `view_id='auth_user'` 400 | `tests/backend/test_agent_router.py::test_agent_cross_view_proposes_switch_and_rejects_invalid_view_id` |
| 3.6 | `test_gemini_sse_provider_headers_models_thought_signature_and_mock_loop` | L269–403 | 單輪 Prefetch；多輪 FC 與 `thoughtSignature`、模型/Header/thinkingConfig 鎖定；頁面不露出模型 ID/側欄/橫幅 | `tests/backend/test_gemini_gateway.py::test_gemini_pure_aggregate_chart_uses_single_round_context_prefetch`, `test_gemini_multi_round_fc_preserves_thought_signature_headers_and_model_lock`; `tests/backend/test_admin_shell_isolation.py::test_dashboard_full_width_standalone_modals_and_no_legacy_ui_tokens` |
| 3.7 | `test_non_superuser_staff_routes_and_semaphore_recovery` | L404–446 | 僅 `view_game` 導覽白名單；HTTP 429 後 `_STREAM_LIMITER` 釋放且回報 `RATE_LIMIT` | `tests/backend/test_rbac_matrix.py::test_limited_staff_nav_routes_and_audit_subtab_hiding`; `tests/backend/test_gemini_gateway.py::test_gemini_http_errors_map_code_and_release_limiter` |
| 3.8 | `test_snap_events_offline_prompt_does_not_misroute` | L447–475 | 鎖定 `snap_events` 問驗證失敗樣本不誤觸切頁 | `tests/backend/test_agent_router.py::test_agent_snap_events_offline_prompt_does_not_misroute` |
| 3.9 | `test_unified_admin_shell_redirect_tabs_permissions_and_isolation` | L476–584 | 轉址、5 分頁與 AI widget、子分頁與唯讀徽章、受限角色權限隱藏、login 與 popup 隔離 | `tests/backend/test_rbac_matrix.py::test_rbac_url_access_matrix`, `test_admin_root_redirect_destinations_by_role`; `tests/backend/test_admin_shell_isolation.py::test_admin_login_and_popup_strictly_isolate_shell_and_ai`, `test_superuser_sees_five_tabs_floating_ai_and_new_tab_frontend_link`, `test_admin_subtabs_readonly_badges_and_game_changeform_header`, `test_limited_staff_topbar_and_page_context_flags` |
| 3.10 | `test_inline_audit_filters_no_context_divider_and_light_topbar_tokens` | L585–695 | 單列下拉篩選與標頭新增鈕、popup 隔離、全寬與獨立彈窗、無 `ig-context-divider`、系統提示禁 LaTeX、亮色 Top Bar token 與 docked 440px | `tests/backend/test_admin_shell_isolation.py::test_changelist_inline_dropdown_filters_and_live_phase_badges`, `test_admin_login_and_popup_strictly_isolate_shell_and_ai`, `test_dashboard_full_width_standalone_modals_and_no_legacy_ui_tokens`, `test_admin_shell_light_theme_tokens_and_no_context_divider`; `tests/backend/test_agent_router.py::test_system_instructions_prohibit_latex_across_all_scopes` |

### 4. `BatchBHardeningTests`（L696–L1161，10 個測試）

| # | 舊測試方法 | 行號 | 驗證內容 | 新測試 ID |
|---|---|---|---|---|
| 4.1 | `test_mask_pii_cjk_adjacent_card_phone_and_no_false_positive_date` | L716–727 | `mask_pii` CJK 鄰接遮罩與不誤殺日期；`safe_csv_cell` 前導空白/換行公式防護 | `tests/backend/test_pii_masking.py::test_mask_pii_handles_cjk_adjacent_patterns_without_date_false_positive`, `test_safe_csv_cell_neutralizes_formula_injection` |
| 4.2 | `test_game_as_dict_sanitizes_gradient_and_checks_allowlist` | L728–743 | `Game.as_dict()` 淨化惡意漸層與檢查白名單 | `tests/backend/test_models.py::test_game_as_dict_sanitizes_malicious_gradient_and_non_allowlisted_file` |
| 4.3 | `test_seed_games_command_idempotent` | L744–750 | 連續 `seed_games` 冪等 | `tests/backend/test_commands.py::test_seed_games_is_idempotent` |
| 4.4 | `test_auth_api_strict_validation_and_rate_limit_and_api_access_404` | L751–796 | 非字串/非 ISO 日期 400、api_access JSON 404、sort=rating/age、frame CSP+no-store、超大 body 413 | `tests/backend/test_auth.py::test_register_invalid_payload_returns_400`, `test_login_invalid_types_or_json_returns_400`, `test_login_oversized_body_returns_413`; `tests/backend/test_rating_access.py::test_api_access_returns_json_404_for_missing_game`, `test_api_games_supports_sort_options`; `tests/backend/test_game_frame_sandbox.py::test_game_frame_sets_csp_no_store_and_sameorigin` |
| 4.5 | `test_receive_event_hardening_and_feedback_phase_export` | L797–863 | 未來時間/`test_phase='all'`/`visible_ms>4h`/無效分類 400；CSV 匯出不截斷 + PII + 公式防護 | `tests/backend/test_telemetry_events.py::test_receive_event_rejects_invalid_payloads_with_400`, `test_receive_event_rejects_future_timestamp_with_400`; `tests/backend/test_feedback_export.py::test_export_feedback_csv_untruncated_masked_and_formula_safe` |
| 4.6 | `test_is_safe_internal_url_blocks_traversal_and_encoded_paths` | L864–878 | `is_safe_internal_url` 允許與封鎖案例 | `tests/backend/test_rbac_matrix.py::test_is_safe_internal_url_allowlist_and_traversal_blocking` |
| 4.7 | `test_popup_isolation_and_invalid_header_key_and_context_key_omitted` | L879–916 | popup 隔離；無效 `X-Gemini-Api-Key` 400；缺 `context_key` 清空 history | `tests/backend/test_admin_shell_isolation.py::test_admin_login_and_popup_strictly_isolate_shell_and_ai`; `tests/backend/test_agent_router.py::test_agent_chat_rejects_invalid_gemini_key_header_with_400`, `test_agent_chat_omitted_context_key_clears_history_fail_closed` |
| 4.8 | `test_real_sse_stream_and_semaphore_contention_and_close` | L917–983 | 真實 SSE 標頭/框架；Per-User(1) 與 Global(4) 爭用降級 `local_rule` | `tests/backend/test_stream_limiter.py::test_agent_chat_real_sse_stream_headers_and_framing`, `test_stream_limiter_per_user_contention_falls_back_to_local_rule`, `test_stream_limiter_global_contention_falls_back_to_local_rule` |
| 4.9 | `test_gemini_parallel_tools_padded_and_text_thought_sig_preserved_and_errors` | L984–1063 | >3 平行工具 1:1 補齊與文字 `thoughtSignature` 保留；HTTP 503 `SERVICE_UNAVAILABLE` | `tests/backend/test_gemini_gateway.py::test_gemini_parallel_tools_padded_1_to_1_and_text_thought_sig_preserved`, `test_gemini_http_errors_map_code_and_release_limiter` |
| 4.10 | `test_stage3_review_fixes_sse_crlf_read1_perms_and_ip_spoof` | L1064–1161 | `read1()` CRLF 跨包；`get_client_ip` 防偽造 XFF；受限 staff 403；junior_analyst 降級與隱藏回饋；登入失敗 10 次後 429 | `tests/backend/test_gemini_gateway.py::test_stream_gemini_round_reassembles_crlf_split_across_read1_chunks`; `tests/backend/test_auth.py::test_get_client_ip_ignores_spoofed_xff_when_proxy_disabled`, `test_get_client_ip_uses_rightmost_xff_when_proxy_enabled`, `test_login_failure_rate_limit_blocks_on_11th_and_resets_on_success`; `tests/backend/test_rbac_matrix.py::test_rbac_url_access_matrix`, `test_junior_analyst_tools_and_views_exclude_unauthorized_feedback_and_events`; `tests/backend/test_dashboard.py::test_dashboard_junior_analyst_redacts_feedback_views`; `tests/backend/test_feedback_export.py::test_export_feedback_csv_denies_staff_without_view_feedback` |

### 5. `GameCatalogAndContractTests`（L1162–L1359，5 個測試）

| # | 舊測試方法 | 行號 | 驗證內容 | 新測試 ID |
|---|---|---|---|---|
| 5.1 | `test_five_layer_asset_security_blocks_traversal_oversized_and_host_access` | L1163–1201 | 五重檔案安全驗證（非法檔名/缺檔/超限/host 耦合/合規通過） | `tests/backend/test_catalog_security.py::test_asset_layer1_rejects_invalid_filenames`, `test_asset_layer2_rejects_missing_file_and_invalid_dir`, `test_asset_layer4_rejects_empty_oversized_and_invalid_utf8`, `test_asset_layer5_blocks_host_coupling_and_base_tag`, `test_asset_valid_self_contained_html_passes` |
| 5.2 | `test_repo_catalog_contract_sandbox_and_frame_smoke` | L1202–1230 | 專案 `validate_catalog` 零錯誤；可玩遊戲 frame 200+CSP+SAMEORIGIN、≥12+ 403；`main.js` sandbox 檢核 | `tests/backend/test_catalog_security.py::test_repo_catalog_passes_strict_validation`; `tests/backend/test_game_frame_sandbox.py::test_seeded_playable_games_frame_smoke_and_restricted_gate`; `tests/static_guards/test_invariants.py::test_sandbox_attribute_and_no_allow_same_origin`（步驟 4） |
| 5.3 | `test_scaffold_game_ai_and_oss_modes_and_validation` | L1231–1303 | `scaffold_game` AI 嚴格合規、拒 `rgba()`/GPL、OSS MIT 匯入並同步 `THIRD_PARTY_NOTICES.md` | `tests/backend/test_commands.py::test_scaffold_game_ai_mode_passes_strict_contract`, `test_scaffold_game_rejects_rgba_gradient_and_gpl_license`, `test_scaffold_game_oss_import_registers_and_updates_notices` |
| 5.4 | `test_seed_games_conflict_free_with_admin_occupied_and_edited_rows` | L1304–1341 | `pk=1` 佔用與 `pk=2` 編輯保留、無衝突補建與冪等 | `tests/backend/test_commands.py::test_seed_games_preserves_admin_edited_rows_and_handles_occupied_pk` |
| 5.5 | `test_zero_unapplied_migrations_and_admin_dropdown_and_snap_games_controls` | L1342–1359 | `makemigrations --check`、Game 新增頁白名單下拉、Dashboard `snap_games` 控制項 | `tests/backend/test_commands.py::test_zero_unapplied_migrations`; `tests/backend/test_admin_shell_isolation.py::test_admin_subtabs_readonly_badges_and_game_changeform_header`; `tests/backend/test_dashboard.py::test_dashboard_phase_live_filter_and_snap_games_controls` |

### 6. `AdminAIRbacRouterAndProposalTests`（L1360–L2017，6 個測試）

| # | 舊測試方法 | 行號 | 驗證內容 | 新測試 ID |
|---|---|---|---|---|
| 6.1 | `test_three_role_rbac_matrix_and_game_health_isolation` | L1405–1488 | 三角色 RBAC 與 `inspect_game_health` 行為指標隔離 | `tests/backend/test_rbac_matrix.py::test_rbac_url_access_matrix`, `test_game_manager_health_tool_isolates_events_and_feedback`, `test_junior_analyst_tools_and_views_exclude_unauthorized_feedback_and_events`, `test_ux_analyst_can_open_game_changeform_and_never_gets_propose_tool` |
| 6.2 | `test_canonical_view_fact_funnel_consistency_spotlighting_and_taint_isolation` | L1489–1556 | 序列漏斗一致、Spotlighting Nonce 封裝、Taint Isolation | `tests/backend/test_dashboard.py::test_canonical_funnel_fact_excludes_non_sequential_orphan_events`; `tests/backend/test_pii_masking.py::test_spotlighting_wraps_nonce_strips_injection_and_neutralizes_angles`; `tests/backend/test_agent_router.py::test_taint_isolation_hides_propose_game_update_even_for_superuser` |
| 6.3 | `test_game_model_clean_enforces_rating_prefix_and_allowlist` | L1557–1585 | `Game.full_clean()` 分級前綴與白名單 | `tests/backend/test_models.py::test_game_clean_rejects_mismatched_rating_label_prefix`, `test_game_clean_rejects_non_allowlisted_game_file` |
| 6.4 | `test_controlled_game_proposal_workflow_commit_reject_security_and_audit` | L1586–1714 | 提案校驗、不預改 DB、owner/CSRF/權限/雙軌稽核、replay/OCC 409、TTL 410、reject、唯讀 Admin | `tests/backend/test_proposals.py::test_create_proposal_rejects_invalid_fields_and_values`, `test_create_proposal_rejects_duplicate_title_duplicate_file_bad_id_and_unauth`, `test_offline_chat_proposal_creates_pending_card_without_mutating_game`, `test_commit_proposal_enforces_owner_csrf_permission_and_writes_dual_audit`, `test_commit_proposal_occ_conflict_ttl_expiry_deleted_game_and_bigint_404`, `test_reject_proposal_cancels_enforces_owner_and_ttl`, `test_game_changeform_propose_tool_locks_target_game_id_and_audit_is_readonly` |
| 6.5 | `test_round1_rbac_and_admin_hardening_regressions` | L1715–1881 | ux_analyst changeform 200、feedback-only 遮蔽與 chat 隔離、無稽核權限隱藏子分頁、各單權限著陸頁與零無效 FK 連結、零權限 403 | `tests/backend/test_rbac_matrix.py::test_ux_analyst_can_open_game_changeform_and_never_gets_propose_tool`, `test_feedback_only_staff_chat_blocks_daily_and_allows_feedback`, `test_feedback_plus_game_staff_omits_interaction_metrics_in_game_health`, `test_limited_staff_nav_routes_and_audit_subtab_hiding`, `test_resolve_staff_landing_url_single_permission_matrix`, `test_proposal_and_profile_admin_render_zero_dead_user_fk_links`, `test_zero_perm_staff_blocked_from_admin_and_agent_chat`; `tests/backend/test_dashboard.py::test_dashboard_feedback_only_staff_redacts_event_analytics` |
| 6.6 | `test_round1_adversarial_input_spotlighting_and_proposal_regressions` | L1882–2017 | NUL/換行、float/bool/bigint ID、空白/CRLF API key、巢狀標籤/零寬/角括號/`|` CSV、跨遊戲鎖定、reject TTL 410、`LogEntry` 文案、自動補全 `rating_label`、`parse_bounded_int`、離線解析器精準度 | `tests/backend/test_agent_router.py::test_agent_chat_rejects_nul_byte_in_message`, `test_agent_chat_rejects_invalid_gemini_key_header_with_400`, `test_offline_proposal_parser_precision`; `tests/backend/test_feedback_export.py::test_receive_feedback_rejects_blank_or_nul_comment`; `tests/backend/test_pii_masking.py::test_mask_pii_blocks_nested_tags_and_zero_width_bypass`, `test_safe_csv_cell_neutralizes_formula_injection`, `test_spotlighting_wraps_nonce_strips_injection_and_neutralizes_angles`; `tests/backend/test_proposals.py::test_create_proposal_rejects_invalid_fields_and_values`, `test_create_proposal_rejects_duplicate_title_duplicate_file_bad_id_and_unauth`, `test_commit_proposal_occ_conflict_ttl_expiry_deleted_game_and_bigint_404`, `test_reject_proposal_cancels_enforces_owner_and_ttl`, `test_commit_proposal_enforces_owner_csrf_permission_and_writes_dual_audit`, `test_game_changeform_propose_tool_locks_target_game_id_and_audit_is_readonly`; `tests/backend/test_models.py::test_game_clean_autofills_blank_rating_label_from_presets`; `tests/backend/test_rbac_matrix.py::test_parse_bounded_int_strict_validation` |

### 7. `FrontendRedesignAndLiveTrackerTests`（L2018–L2172，2 個測試）

| # | 舊測試方法 | 行號 | 驗證內容 | 新測試 ID |
|---|---|---|---|---|
| 7.1 | `test_frontend_removes_homework_ui_and_injects_phase` | L2035–2054 | 首頁去作業化 UI、隱私聲明、訪客/會員 `live`、員工 `self_test` | `tests/backend/test_rating_access.py::test_frontend_home_removes_homework_ui_and_injects_live_phase_for_guest`, `test_frontend_injects_live_phase_for_member_and_self_test_for_staff` |
| 7.2 | `test_live_phase_api_dashboard_admin_and_agent_filters` | L2055–2172 | `live` 事件/回饋 API、Dashboard `?phase=live`、Admin 綠徽章、Agent 中英偵測防誤判、CSV `live` 匯出、detail/play `self_test`、`api_login` `is_staff` | `tests/backend/test_telemetry_events.py::test_receive_event_accepts_valid_test_phases`, `test_receive_event_rejects_invalid_payloads_with_400`; `tests/backend/test_feedback_export.py::test_receive_feedback_stores_valid_submission`, `test_export_feedback_csv_filters_live_phase_with_chinese_label`; `tests/backend/test_dashboard.py::test_dashboard_phase_live_filter_and_snap_games_controls`; `tests/backend/test_admin_shell_isolation.py::test_changelist_inline_dropdown_filters_and_live_phase_badges`; `tests/backend/test_agent_router.py::test_detect_filters_and_navigation_scoring_for_live_phase`; `tests/backend/test_rating_access.py::test_frontend_injects_live_phase_for_member_and_self_test_for_staff`; `tests/backend/test_auth.py::test_login_valid_staff_returns_is_staff_true` |
