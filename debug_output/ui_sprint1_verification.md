# Turbojet Studio · UI Sprint 1

## Kết quả ngày 14/12/2026

Đã qua 304/304 test trong 35 suite. Có 295 test hiện hữu và 9 test mới. Mỗi suite chạy trong tiến trình riêng với `QT_QPA_PLATFORM=offscreen`.

Đã dùng `C:\Users\PC\scoop\apps\python\3.11.5\python.exe` với `-X utf8 -m unittest -v turbojet_studio.tests.<tên_suite>`.

| Phép đo test_ui_m2 | RSS (MiB) | Giới hạn (MiB) |
|---|---:|---:|
| Tiến trình suite | 137.5 | < 220 |
| Khởi động lạnh | 112.5 | < 150 |

`[M2 TELEMETRY] Suite Process RSS=137.5 MB (1.70%) | Host RAM=86.5% (1.07/7.89 GB) | COLD_FALLBACK_OK BACKEND=offscreen_multiview_png RSS_MB=112.5`

## Kiểm tra tệp bảo vệ

Đã so sánh từng đường dẫn và SHA-256 trước và sau bằng `compute_protected_tree_manifest()`. Mã băm tổng hợp được tính trên JSON của manifest với `sort_keys=True`.

| Phạm vi | Số tệp | Sai lệch | SHA-256 trước và sau |
|---|---:|---:|---|
| Mặc định | 133 | 0 | `9c863b339d2c990f0bf2d414c352b458f68e420a62d5dc66f02a35e94dcdbd1d` |
| Toàn bộ papers/ | 254 | 0 | `40b0c1c98b7185da64274dc2d4348716d6ea6b1508a77b9df552dd46f20ede85` |

## Giới hạn kiểm chứng

Đã thử bố cục Qt offscreen ở 1280×690, 1280×720 và 1366×768. Các test dùng dữ liệu CAE, QA/HIL, bench và build giả lập. Test phát hành bắt đầu từ một dự án kiểm thử có sẵn các kiểm tra đầu vào khác. Kết quả chỉ xác nhận luồng phần mềm. Mọi hồ sơ sản xuất thực tế vẫn cần bằng chứng và phê duyệt riêng.

## Kết quả từng suite

| Suite | Số test | Thời gian unittest (giây) | Kết quả |
|---|---:|---:|---|
| `test_all_124_gates` | 9 | 2.680 | PASS |
| `test_blank_sheet_and_project_io` | 10 | 14.431 | PASS |
| `test_blueprint_dossier_v1_0_1` | 5 | 11.282 | PASS |
| `test_cae_fea_and_ross_verification` | 9 | 2.264 | PASS |
| `test_catalogs_and_materials` | 7 | 6.853 | PASS |
| `test_cfd_cht_and_calibration` | 6 | 2.241 | PASS |
| `test_design_state_and_ledger` | 6 | 0.909 | PASS |
| `test_fast_pipeline_and_je180_regression` | 5 | 17.218 | PASS |
| `test_generic_sizing_and_calibration` | 7 | 9.199 | PASS |
| `test_geometry_sync_views_and_reports` | 7 | 4.986 | PASS |
| `test_guided_workflow_and_end_to_end_release` | 7 | 35.732 | PASS |
| `test_input_normalization` | 6 | 1.325 | PASS |
| `test_interactive_3d_explainer` | 7 | 5.703 | PASS |
| `test_llm_gate_fixer_v1_1` | 4 | 13.280 | PASS |
| `test_llm_mission_pareto_v1_2` | 3 | 12.792 | PASS |
| `test_manufacturing_geometry_gdt_and_bom` | 9 | 9.593 | PASS |
| `test_master_graph` | 7 | 1.243 | PASS |
| `test_mdo_architecture_and_mission` | 6 | 13.983 | PASS |
| `test_mdo_llm_m3` | 15 | 30.558 | PASS |
| `test_mdo_variable_preservation` | 5 | 6.611 | PASS |
| `test_mission_envelope_and_maps` | 7 | 5.806 | PASS |
| `test_parameter_provenance` | 5 | 1.088 | PASS |
| `test_parametric_geometry_kernel` | 12 | 8.643 | PASS |
| `test_remote_job_bundle_v2` | 10 | 5.441 | PASS |
| `test_remote_m4` | 9 | 15.122 | PASS |
| `test_secondary_air_and_thermal_network` | 7 | 3.667 | PASS |
| `test_sizing_policy` | 7 | 4.276 | PASS |
| `test_throughflow_quasi3d` | 7 | 2.974 | PASS |
| `test_ui_m2` | 10 | 36.308 | PASS |
| `test_ui_sprint1_blank_sheet_ux` | 9 | 46.967 | PASS |
| `test_verification_status` | 7 | 1.913 | PASS |
| `test_vv_stage1_cycle_comp` | 15 | 14.985 | PASS |
| `test_vv_stage2_comb_turb` | 18 | 24.216 | PASS |
| `test_vv_stage3_struct_ctrl` | 20 | 17.495 | PASS |
| `test_vv_stage4_dfam_arch` | 21 | 7.065 | PASS |
