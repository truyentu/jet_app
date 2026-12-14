# Turbojet Studio · UI Sprint 2 (`UI-08` → `UI-15` + Hậu kiểm Review GPT-6.3-Astra)

## Kết quả kiểm chứng sau khi sửa đủ 30/30 finding (`5 P0 + 18 P1 + 7 P2`)

Đã vượt qua **316/316 test trong 36/36 suite** (304 test hiện hữu + 12 test hồi quy & soak của UI Sprint 2). Mỗi suite chạy trong tiến trình Python độc lập (`PYTHONDONTWRITEBYTECODE=1`, `QT_QPA_PLATFORM=offscreen`) bằng `C:\Users\PC\scoop\apps\python\3.11.5\python.exe`.

| Phép đo bộ nhớ & ổn định | Kết quả thực đo | Giới hạn / Mục tiêu |
|---|---:|---:|
| `test_ui_m2` — Tiến trình suite | `141.5 MiB` | `< 220 MiB` |
| `test_ui_m2` — Khởi động lạnh (cold-start) | `114.2 MiB` | `< 150 MiB` |
| `test_ui_sprint2_technical_screens` — Soak 4 chu kỳ | `873 widgets`, `0 dialogs`, `ΔRSS = 0.4 MiB` | Không rò rỉ dialog/widget, `ΔRSS < 32 MiB`, giữ đúng `1280×690` |

`[M2 TELEMETRY] Suite Process RSS=141.5 MB (1.75%) | Host RAM=87.7% (0.97/7.89 GB) | COLD_FALLBACK_OK BACKEND=offscreen_multiview_png RSS_MB=114.2`

## Tóm tắt đóng 30/30 finding từ Review `GPT-6.3-Astra` (`thread 01a2722d`)

- **5 P0 (Blocker / An toàn & Tính đúng đắn):**
  - `P0-01`: `AirThermalNetworkWidget` & `thermal_network.py` dùng `secondary_air_summary` / `thermal_summary` authoritative (lưu đủ `heat_soak_history` 6 cột gồm cả `back`), báo `FAILED` khi không hội tụ và bảo toàn cảnh báo `HOT GAS INGESTION`; Legacy gắn nhãn `STANDALONE PREVIEW`.
  - `P0-02`: Kết quả MDO/Pareto được gắn fingerprint theo contract hiện hành, tự invalidate khi đổi lock/mission/map/calibration; `apply_pareto_candidate()` áp dụng `cand.x_values` với `ParameterSource.MDO`, giữ lock, tăng `revision` và xác minh lại tính khả thi trước khi commit.
  - `P0-03`: `AsBuiltCmmDialog` bỏ tự chạy `evaluate()` trong constructor, khởi tạo `AWAITING MEASUREMENTS` với các ô nhập đo bằng `0`, yêu cầu xác nhận rõ và xóa sạch kết quả/SHA/bảng ngay khi giá trị thay đổi.
  - `P0-04`: Đưa digest `component_maps` vào `compute_input_contract_sha256()` và `JobIdentity` V2; `attach_component_maps` / `reset_component_maps` vô hiệu hóa 3D evidence, freeze, review, MDO và `coupled_mda_converged` ngay lập tức (nhưng không làm gì nếu import lại payload y hệt).
  - `P0-05`: Đổi cache UI từ `state_sha256` sang định danh object `DesignState` bất biến + tham số riêng của panel (`vortex`, `catalog_repository`, `graph`).
- **18 P1 (`P1-01` → `P1-18`):**
  - Tọa độ off-design thật `(Nc, beta, mdot_c, PR_c, PR_t, flow_factor, eta_t, compressor_ood, turbine_ood)` được xuất từ `fast_pipeline.py` / `cycle_thermo_cht.py` lên đồ thị bản đồ; validation chặt `INVALID MAP PAYLOAD` không silent fallback; phân biệt `Cycle design` vs `Map evaluation`, choke từ `ev["choked"]` và tự co giãn trục Y.
  - Giới hạn ổ bi tách riêng Front `403.15 K` / Rear `473.15 K` (và Foil `698.15 K`), ghi nhận thực nhiệt độ `back` trong `heat_soak_history`, bổ sung `_clear_results()` tránh `AssertionError` theo chuỗi `A → B lỗi → A`.
  - `CAEEvidenceDialog` giải mã đúng cả schema V1 (`mass_balance_err_pct`, `comb_cfd_energy_err_pct`, `campbell_*`, `pato_crack_index_mssi_max`) và V2 (`missing_nd`, `crossings`, `gci_pct`, `energy_err_pct`), lưu riêng `last_attempted_audit` vs `last_applied_audit` để xem rõ bản `REJECTED — NOT APPLIED`, dùng `VerificationSummary` chống hiển thị `PASS` sai trên state `STALE` hoặc từ tổng `passed_count`.
  - Truyền `catalog_repository` vào `Viewport3DWidget` (khớp 100% Cold/Mfg SHA với BOM), dừng vòng lặp reload WebGL ở Cold/Mfg, rollback combo khi `build_geometry_chain` lỗi.
  - `CalibrationManagerDialog` subscribe trực tiếp signal giải bất đồng bộ, khóa nút khi đang solve, chặn Apply/Rollback trên Legacy, giao dịch an toàn khi solve lỗi, hiện banner OOD analytical fallback, và đánh dấu `CALIBRATION_UNAVAILABLE` sau save/reload dự án.
  - `MaterialTempProbeSpin` hỗ trợ 2 chữ số thập phân (`293.15 K`) + nút nhảy tới nhiệt độ bản ghi; BOM tách `Known mass subtotal` + `Unknown mass N/M` (không cộng `None` thành `0`); đầy đủ tiêu chí C1/C4; `RevisionCompareDialog` xếp revision theo chuỗi `WORKSPACE_SAVE`, tách diff `Values/Sources/Locks`, báo `DRAFT_ONLY` và xóa bảng khi lỗi; `apply_theme()` không xóa dirty edits của `SpecEditor`; chặn rò rỉ dialog khi build chain lỗi; thanh workflow/lazy action tôn trọng `is_solving`; manufacturing blockers & splitter bản đồ hiển thị gọn không vượt `1280×690`.
- **7 P2 (`P2-01` → `P2-07`):**
  - Thêm `VersionedCalibrationStore.records`, kiểm tra chặt JSON calibration (`bool`/`None`/`feature_names`), tách `Selected by pipeline` / `Preview screening` / `Not evaluated` trong Catalog Browser, và mở rộng [test_ui_sprint2_technical_screens.py](file:///c:/Users/PC/Documents/jet_engine/turbojet_studio/tests/test_ui_sprint2_technical_screens.py) thành 12 test hồi quy + soak test 4 chu kỳ.

## Kiểm tra tệp bảo vệ & phạm vi thay đổi

So sánh bằng `compute_protected_tree_manifest()` và manifest SHA-256 trước UI Sprint 2:

| Phạm vi | Số tệp | Sai lệch | SHA-256 trước và sau |
|---|---:|---:|---|
| Mặc định (Golden + Schemas + Specs + Index) | 133 | 0 | `9c863b339d2c990f0bf2d414c352b458f68e420a62d5dc66f02a35e94dcdbd1d` |
| Toàn bộ bao gồm `papers/` | 254 | 0 | `40b0c1c98b7185da64274dc2d4348716d6ea6b1508a77b9df552dd46f20ede85` |

- **Tệp xóa:** `0`
- **Tệp thêm mới (7 tệp mã nguồn & test + báo cáo này):**
  - `turbojet_studio/ui/catalog_material_panel.py`
  - `turbojet_studio/ui/component_maps_panel.py`
  - `turbojet_studio/ui/physics_networks_panel.py`
  - `turbojet_studio/ui/cae_evidence_dialog.py`
  - `turbojet_studio/ui/manufacturing_panels.py`
  - `turbojet_studio/ui/advanced_tools_dialogs.py`
  - `turbojet_studio/tests/test_ui_sprint2_technical_screens.py`
- **Tệp mã nguồn chỉnh sửa (20 tệp trong `turbojet_studio/`):**
  - `turbojet_studio/cae/calibration.py`, `turbojet_studio/cae/campbell_evaluator.py`
  - `turbojet_studio/core/ast_gate_engine.py`, `turbojet_studio/core/parameter_provenance.py`, `turbojet_studio/core/verification_status.py`
  - `turbojet_studio/remote/audit_v2.py`, `turbojet_studio/remote/contract_auditor.py`
  - `turbojet_studio/solvers/cycle_thermo_cht.py`, `turbojet_studio/solvers/fast_pipeline.py`, `turbojet_studio/solvers/secondary_air_network.py`, `turbojet_studio/solvers/thermal_network.py`
  - `turbojet_studio/solvers/maps/compressor_map.py`, `turbojet_studio/solvers/maps/map_repository.py`, `turbojet_studio/solvers/maps/turbine_map.py`
  - `turbojet_studio/ui/component_spec_view.py`, `turbojet_studio/ui/controller.py`, `turbojet_studio/ui/gate_inspector.py`, `turbojet_studio/ui/main_window.py`, `turbojet_studio/ui/pareto_plots.py`, `turbojet_studio/ui/viewport_3d.py`

## Kết quả từng suite (36/36 PASS — 316/316 test)

| # | Suite | Số test | Thời gian (s) | Kết quả |
|---:|---|---:|---:|---|
| 01 | `test_all_124_gates` | 9 | 2.1 | PASS |
| 02 | `test_blank_sheet_and_project_io` | 10 | 9.5 | PASS |
| 03 | `test_blueprint_dossier_v1_0_1` | 5 | 9.5 | PASS |
| 04 | `test_cae_fea_and_ross_verification` | 9 | 2.4 | PASS |
| 05 | `test_catalogs_and_materials` | 7 | 5.0 | PASS |
| 06 | `test_cfd_cht_and_calibration` | 6 | 2.3 | PASS |
| 07 | `test_design_state_and_ledger` | 6 | 0.8 | PASS |
| 08 | `test_fast_pipeline_and_je180_regression` | 5 | 15.9 | PASS |
| 09 | `test_generic_sizing_and_calibration` | 7 | 5.9 | PASS |
| 10 | `test_geometry_sync_views_and_reports` | 7 | 5.4 | PASS |
| 11 | `test_guided_workflow_and_end_to_end_release` | 7 | 26.2 | PASS |
| 12 | `test_input_normalization` | 6 | 1.4 | PASS |
| 13 | `test_interactive_3d_explainer` | 7 | 5.4 | PASS |
| 14 | `test_llm_gate_fixer_v1_1` | 4 | 10.8 | PASS |
| 15 | `test_llm_mission_pareto_v1_2` | 3 | 10.8 | PASS |
| 16 | `test_manufacturing_geometry_gdt_and_bom` | 9 | 9.0 | PASS |
| 17 | `test_master_graph` | 7 | 1.3 | PASS |
| 18 | `test_mdo_architecture_and_mission` | 6 | 12.2 | PASS |
| 19 | `test_mdo_llm_m3` | 15 | 29.1 | PASS |
| 20 | `test_mdo_variable_preservation` | 5 | 5.8 | PASS |
| 21 | `test_mission_envelope_and_maps` | 7 | 5.5 | PASS |
| 22 | `test_parameter_provenance` | 5 | 2.3 | PASS |
| 23 | `test_parametric_geometry_kernel` | 12 | 7.9 | PASS |
| 24 | `test_remote_job_bundle_v2` | 10 | 5.6 | PASS |
| 25 | `test_remote_m4` | 9 | 18.7 | PASS |
| 26 | `test_secondary_air_and_thermal_network` | 7 | 3.8 | PASS |
| 27 | `test_sizing_policy` | 7 | 5.1 | PASS |
| 28 | `test_throughflow_quasi3d` | 7 | 3.0 | PASS |
| 29 | `test_ui_m2` | 10 | 33.9 | PASS |
| 30 | `test_ui_sprint1_blank_sheet_ux` | 9 | 35.0 | PASS |
| 31 | `test_ui_sprint2_technical_screens` | 12 | 37.6 | PASS |
| 32 | `test_verification_status` | 7 | 2.4 | PASS |
| 33 | `test_vv_stage1_cycle_comp` | 15 | 12.9 | PASS |
| 34 | `test_vv_stage2_comb_turb` | 18 | 20.3 | PASS |
| 35 | `test_vv_stage3_struct_ctrl` | 20 | 15.9 | PASS |
| 36 | `test_vv_stage4_dfam_arch` | 21 | 7.3 | PASS |
