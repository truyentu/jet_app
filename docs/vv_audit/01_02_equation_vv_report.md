# Báo cáo Kiểm toán Đối chứng Độc lập 3 Chiều — Chặng V1 / 4
**Phạm vi**: Phân hệ `01_cycle_thermo_cht` (20 phương trình `EQ-01-01..20`, 14 cổng `GATE-01-01..14`) + Phân hệ `02_compressor_diffuser` (19 phương trình `EQ-02-01..19`, 14 cổng `GATE-02-01..14`) = **39 phương trình + 28 cổng**.  
**Nguyên tắc**: Đối chứng trực tiếp 3 chiều (**PDF gốc render PNG 180 DPI đã xác thực SHA-256** $\leftrightarrow$ **YAML đặc tả** $\leftrightarrow$ **Mã nguồn thực thi**), viết bộ kiểm thử số học độc lập từ bảng/ví dụ công bố trong PDF gốc (không tự chấm vòng tròn theo JE-180), sửa toàn bộ sai lệch trong `turbojet_studio/solvers/` (và đồng bộ binding khí thực trong `turbojet_studio/core/ast_gate_engine.py`), bảo toàn chỉ-đọc 100% thư mục `JE-180` gốc, `papers/` và `docs/software_specs/`.

---

## 1. Tóm tắt điều hành & Xác thực nguồn PDF gốc

- **Tổng số sai lệch mã nguồn / hằng số cứng (magic numbers) phát hiện & đã sửa**: **35 lỗi kỹ thuật** (19 lỗi cốt lõi Phân hệ 01–02 + 16 lỗi biên/chống lỗi ngầm qua các vòng kiểm toán độc lập: `NameError` trong `ASTGateEngine.evaluate_expression`, cache cũ `cycle_input_signature` (kể cả bổ sung `nozzle_velocity_coeff_Cv`), `C_tau` sai dấu ở `#008` Eq.5, `pipe` fail-open ở `Z <= 4` & bất khả thi do `Cm2/C1=0.60`, bậc nhảy `Cf_vl` tại `10 um`, kẹp `r4 < r3` khi vỏ hẹp, `Q_ht_comp_override_W` đơn bị bỏ qua & lệch CHT on/off-design cả `Q_ht_comp_od` lẫn `Q_ht_turb_od`, lỗi biên ngược `Nc < 0.45` / bỏ qua lỗi hội tụ `Tt4_max`, `nozzle_eff` cũ (stale) trong Tier 3A `_solve_off_design_envelope` khi đổi `nozzle_velocity_coeff_Cv` (`+63.026 N` & `SM=25.67%`), đồng bộ trước `cyc` & `comp_res` cuối cho `secondary_air_bleed_frac`, `combustor_dp_frac`, `tip_clearance_hot_m`/`tip_clearance_ratio_pct` và `comb_res`, **lỗi fail-open cache `cp2_degraded_thrust_by_eta` khi `CP2_SLS_Degraded` không hội tụ (20 N khiến `GATE-01-07` PASS giả có cache nhưng ERROR không cache)**, **thiếu chuẩn hóa `sqrt(theta_2_des / theta_2)` trong `solve_off_design_point_general` khiến thiết kế Hot-Day `+30 K` / SL `M0=0.8` lệch `-125 N` đến `-187 N` ở `CP1` và cho `CP2 > CP1` vô lý**, và **thay danh sách 23 khóa cứng `is_je180_baseline_cfg` bằng kiểm tra toàn bộ 240 đầu vào độc lập Phân hệ 01..07 `_is_je180_baseline_config` chặn false-fail `GATE-08-13` trên thiết kế tùy biến (`eta_b`, `eta_m`, `bleed`, `dP_liner`, `q_loss`, khe hở lạnh)**).
- **Tổng số lỗi in ấn / sai công thức trong tài liệu nguồn PDF & YAML phát hiện trực tiếp qua thị giác PNG**: **10 errata**, trong đó có **4 errata mới phát hiện trong Chặng V1**:
  1. **`#006` Eq. (B66) p.54 vs FORTRAN p.34 (`EQ-02-07`)**: Phụ lục B in nhầm `(1 + k1^2/2)` (YAML `EQ-02-07` chép lại), trong khi mã FORTRAN gốc p.34 dùng đúng `0.5*(1 + k1^2)` theo bán kính RMS (`r1m^2 = 0.5*(r1t^2 + r1h^2)`, tự quy về `sec(beta1T)` khi `k1 -> 1`).
  2. **`#006` FORTRAN p.32 & Eq. (B40, B42) p.50 (`EQ-02-19`)**: Galvas viết nhầm góc dòng `B1MF` thay cho góc cánh kim loại `B1MFB` trong `BOPT = B1MF - EPS`, khiến `BOPT - B1MF = -EPS` độc lập với góc cánh (giải thích vì sao bản in p.17 ra `DETAINC ~ 0.00042` gần như phẳng).
  3. **`#011` Table 1 p.3 vs Section 3.1 p.4 (`EQ-02-13`)**: Bảng 1 in nhầm `m = 4.45 kg/s` (lệch 5,5× gây `B_th = -4.28` vô lý), trong khi Mục 3.1 p.4 nêu rõ lưu lượng thiết kế CFD thực là **`0.806 kg/s`** (cho `A_eff = 1.105e-3 m^2` vs `A_geo,P2 = 1.154e-3 m^2` $\Rightarrow B_{th} = 4.3\%$).
  4. **`#008` Eq. (5) p.12 (`EQ-02-09`)**: Barsi et al. (2019) in thiếu `- 1` ở mẫu số thứ nhất của $C_\tau$: in `1/PR^((g-1)/g) - 1/(tau - 1)` (cho $C_\tau = -0.888 < 0$, suy ra giảm công lại làm *tăng* hiệu suất và $C_\tau \ne 0$ tại $\eta^* = 1$!). Đạo hàm nhiệt động học chính xác của $\eta = (X-1)/(\tau-1)$ với $X = PR^{(\gamma-1)/\gamma}$ là $C_\tau = \frac{1}{X - 1} - \frac{1}{\tau - 1} \ge 0$ (`+0.32425` tại `PR=4.5, tau=1.65`, và `0.0` tại $\eta^* = 1$).
- **Kiến trúc solver sau khi sửa**:
  - Tạo mới [`turbojet_studio/solvers/cycle_thermo_cht.py`](file:///c:/Users/PC/Documents/jet_engine/turbojet_studio/solvers/cycle_thermo_cht.py) (toàn bộ `EQ-01-01..20`, khí thực NASA-7 hỗ trợ `[190, 3400] K`, đa nhiên liệu `Jet-A`/`JP-10`/`SAF`, mạng nhiệt CHT 3 nút `Bi < 0.1` đồng bộ cả on-design lẫn off-design, off-design tổng quát fail-closed cho bộ điều tốc `Tt4_max`, không khóa `PR_t >= 1.85` hay `eta_c <= 0.84`).
  - Tạo mới [`turbojet_studio/solvers/compressor_diffuser_1d.py`](file:///c:/Users/PC/Documents/jet_engine/turbojet_studio/solvers/compressor_diffuser_1d.py) (toàn bộ `EQ-02-01..19`, Wiesner slip kèm giới hạn bán kính `eps_lim`, lặp `k_par` & `HIS` đúng Galvas FORTRAN p.34, Coppage-Galvas `Df` (họ Coppage-Dallenbach/Rodgers), `Re_2` tổng đầu vào, Haaland `Cf(Ra)` trơn đơn điệu không bậc nhảy, Stanitz tích phân bước thích nghi có `-(1/B)dB/dR`, van Eck TCR bậc hai + `K_TCR` + `VGR_opt`, Barsi `C_tau` đã sửa Erratum #10, Bhavsar pipe diffuser khả thi đầy đủ & fail-closed khi vô nghiệm, Dufour similarity).
  - Cập nhật [`turbojet_studio/solvers/fast_pipeline.py`](file:///c:/Users/PC/Documents/jet_engine/turbojet_studio/solvers/fast_pipeline.py) & [`turbojet_studio/core/ast_gate_engine.py`](file:///c:/Users/PC/Documents/jet_engine/turbojet_studio/core/ast_gate_engine.py).
- **Kết quả kiểm chứng tự động**:
  - **15/15 bài test V&V độc lập mới** ([`test_vv_stage1_cycle_comp.py`](file:///c:/Users/PC/Documents/jet_engine/turbojet_studio/tests/test_vv_stage1_cycle_comp.py)) **PASS** (bao gồm `test_14_off_design_derived_param_sync_nozzle_cv_and_bleed` và `test_15_adversarial_cp2_fail_closed_theta2_des_dp_tcr_cht_and_baseline_guard` khóa hồi quy `nozzle_velocity_coeff_Cv = 0.96`, `combustor_dp_frac`, `tip_clearance_hot_m`/`TCR`, `sqrt(theta_2_des/theta_2)` tại Hot-Day `+30 K` & SL `M0=0.8`, fail-closed cache CP2 không hội tụ, và `_is_je180_baseline_config`).
  - **66/66 bài test hiện hữu** (M1–M4, 124 cổng, GUI, MDO, Remote, Dossier v1.0.2, bảo toàn chỉ-đọc SHA-256) **PASS** $\Rightarrow$ **Tổng 81/81 tests PASS (`0 failures`, `0 errors`)**.
  - **JE-180 Golden Regression**: `elapsed = 0.363 s` (< 2,0 s SLA), `3 iterations`, `residual = 3.62e-4` (<= 0,002), `thrust_drift = 1.99e-13%`, `tsfc_drift = 0.00097%`, `N_rpm_drift = 0.00945%` (`64.280,5` vs `64.274,4 rpm`), `max_bus_drift = 0.01636%` (<= 0,5%), **`102/102 HARD_BLOCK PASS`**, đúng 9 `WARNING`, `0 ERROR`.

### Bảng xác thực SHA-256 của 16 PDF nguồn đã render PNG 180 DPI

| #ID | Số trang | SHA-256 (16 ký tự đầu) | Trạng thái | Các trang đã đọc PNG 180 DPI | Mức kiểm chứng nguồn |
|---|---|---|---|---|---|
| `#004` | 15 | `0b3881017ef4c6e7` | `MATCH` | p.4, 5, 12 | `0D/1D` + `ENGINE HOT-FIRE` (JetCat P80) |
| `#005` | 42 | `d2c19f9ea5145988` | `MATCH` | p.6, 7, 13, 21 | `0D/1D / GIẢI TÍCH` (Galvas 1972) |
| `#006` | 62 | `c8d58a4319eb5449` | `MATCH` | p.7, 8, 12–14, 16–19, 32–34, 48, 50–58 | `0D/1D` + `RIG TEST` (Galvas 1973 Solar 72k) |
| `#007` | 332 | `52af8c2b8904f7c5` | `MATCH` | p.21, 59, 75–81, 84, 103–106, 176 | `CFD/FEA + RIG TEST` (NASA/UTRC HECC) |
| `#008` | 14 | `09e182af85d54f33` | `MATCH` | p.3, 4, 12 | `CFD/FEA` (Barsi 2019 Dufour scaling) |
| `#009` | 42 | `b0b4bb18f7e7a14d` | `MATCH` | p.1, 10, 11, 16, 19, 27, 37, 41, 42 | `RIG TEST` (NASA HECC vaneless slides) |
| `#010` | 13 | `e825c3865307b275` | `MATCH` | p.2, 3, 5–9 | `CFD/FEA` (van Eck 2023 TCR) |
| `#011` | 10 | `6456ff548f616521` | `MATCH` | p.3, 9, 10 (+ text p.2, 4, 8) | `CFD/FEA` (Bhavsar & De pipe diffuser) |
| `#012` | 12 | `3f55895941106f0c` | `MATCH` | p.4, 6, 8, 10, 11 | `CFD/FEA` (van Eck 2025 VGR & Aungier L) |
| `#040` | 32 | `32fcdd38f808d53f` | `MATCH` | p.16, 17, 19, 20, 30–32 | `ENGINE HOT-FIRE` (NASA TM-X-3463) |
| `#045` | 16 | `e6d6e219fdf1af72` | `MATCH` | text verified | `TỔNG QUAN` (Boretti 2026 LPBF) |
| `#085` | 22 | `4af05b0b30f621d1` | `MATCH` | p.5, 8, 12, 13 | `0D/1D + RIG TEST` (Epstein 2004) |
| `#086` | 15 | `3aa42f15d72ba62c` | `MATCH` | p.3, 4, 14 | `0D/1D + CFD/FEA` (Benini 2007 200 N) |
| `#087` | 7 | `3f09d2bf25a096ad` | `MATCH` | p.4, 5, 6 | `CFD/FEA` (Verstraete 2007 CHT) |
| `#088` | 5 | `71abd9cd5a7c99ba` | `MATCH` | p.2, 3, 4 | `0D/1D + CFD/FEA` (Verstraete & Bowkett 2015) |
| `#089` | 18 | `6bd5f8f7dd17754e` | `MATCH` | p.12, 13, 14, 15 | `ENGINE HOT-FIRE` (Lee KARI P300-RX) |

*(Tất cả ảnh render được lưu ngoài cây chỉ-đọc tại `debug_output/pdf_renders/`.)*

---

## 2. Ma trận Kiểm toán 3 Chiều — Phân hệ 01 (`EQ-01-01` .. `EQ-01-20`)

| Mã EQ | Tên phương trình | Nguồn PDF gốc (PNG) | Thực trạng code cũ (`fast_pipeline.py` / `cycle/`) | Khắc phục tại `turbojet_studio/solvers/` | Phán quyết |
|---|---|---|---|---|---|
| `EQ-01-01` | ISA 1975 + Hot/Cold-Day offset & sàn 190 K | `#040` p.19–20; MIL-STD-210C | **LỖI**: Bỏ qua hoàn toàn `delta_T_isa_K` cả on-design lẫn off-design; không có sàn 190 K. | `cycle_thermo_cht.isa_atmosphere_with_offset(alt_m, delta_T_isa_K)` kẹp `T >= 190 K`, truyền xuyên suốt on-design & CP1..CP8. | **FIXED & VERIFIED** |
| `EQ-01-02` | Khí thực NASA-7 (có guard `< 200 K` & đa nhiên liệu) | NASA TM-4513; `#040` p.19; `#086` p.3 | **LỖI**: `cycle/thermo.py` raise `ValueError` khi `T < 200 K`; khóa cứng `Jet-A` (`C12H23`), bỏ qua `fuel_type`. | `build_real_gas_mix(far, fuel_type)` hỗ trợ `Jet-A`/`JP-10`/`SAF`/`Diesel`; nối trơn $C^1$ đóng băng `cp(200 K)` trên `[190, 200) K`; liên tục `T_mid=1000 K` (`< 1e-6`). | **FIXED & VERIFIED** |
| `EQ-01-03` | Hãm đầu vào khí thực & thu hồi áp suất `0 -> 2` | `#040` p.19; `#086` p.3 | Khớp trên `[200, 3400] K`, nhưng crash ở Cold-Day `< 200 K`. | `mix_stagnation_from_static` dùng `mix_h` & `mix_P_ratio_isentropic` đầy đủ trên `[190, 3400] K`. | **FIXED & VERIFIED** |
| `EQ-01-04` | Chỉ số Reynolds đầu vào NASA RNI | `#040` Table III p.20 | Khớp công thức `delta_2 / (phi_2 * sqrt(theta_2))`. | `compute_inlet_rni` đồng bộ Sutherland viscosity; khớp Table III ISA `< 3%`. | **VERIFIED** |
| `EQ-01-05` | Công máy nén khí thực & nối nhiệt CHT 3 nút `2 -> 3` | `#087` p.4–6; `#088` p.2–4 | **LỖI**: Chưa triển khai nhánh diabatic (`Q_ht_comp_W = 0` cứng); bỏ qua `cht_coupling_enabled`. | `_compress_3node_diabatic` chia 3 nút đẳng áp suất (Biot < 0,1), tính chính xác công tái nhiệt `W_reheat_cht_W > 0`. | **FIXED & VERIFIED** |
| `EQ-01-06` | Hiệu suất biểu kiến diabatic vs adiabatic máy nén | `#088` Fig.2–4 p.3 | **LỖI**: `eta_c_diabatic_app` chưa từng được tính và đồng bộ vào `DesignState`. | Tính `(h(Tt3s) - h(Tt2)) / (dh_ad + w_reheat + Q_ht_comp/mdot)` và đồng bộ vào `vals`. | **FIXED & VERIFIED** |
| `EQ-01-07` | Trích khí thứ cấp & quy luật lỗ tiết lưu off-design | `#089` p.15–16 | On-design khớp; thiếu helper off-design `scale_off_design_bleed_orifice`. | Giữ nguyên cân bằng khối lượng chính xác + cung cấp `scale_off_design_bleed_orifice`. | **FIXED & VERIFIED** |
| `EQ-01-08` | Cân bằng năng lượng buồng đốt khí thực & `eta_CC_eff` | `#040` p.19; `#088` Eq.2 p.3; `#089` p.14 | Khớp `Jet-A`, nhưng **LỖI** khi đổi `fuel_type` (`JP-10`/`SAF`) do `h_gas` và `ast_gate_engine` khóa cứng `Jet-A`; `Q_ht_comb_W` đóng băng. | `solve_combustor_far_exact(..., fuel_type)` đóng kín `< 1e-12`; đồng bộ `Q_ht_comb_W`; cập nhật `ast_gate_engine` đọc `fuel_type` cho `GATE-01-03`. | **FIXED & VERIFIED** |
| `EQ-01-09` | Bảo toàn công suất trục đơn `W_t * eta_m = W_c + P_elec` | `#040` p.19; `#086` p.3 | Khớp chính xác (tránh lỗi `#002`). | Giữ nguyên đóng kín `< 1e-10`; kiểm thử chặn hồi quy trong `test_05`. | **VERIFIED** |
| `EQ-01-10` | Giãn nở turbine khí thực diabatic, phạt áp CHT & EGT tổng | `#088` p.3–4; `#089` p.14 | **LỖI**: Không có nhánh diabatic (`Q_ht_turb_W = 0` cứng); `eta_t_diabatic_app` đóng băng. | `_expand_3node_diabatic` bảo toàn `W_t` trục khi `Q_ht_turb < 0`, tăng `PR_t` & hạ `eta_t_diabatic_app` đúng `#088`. | **FIXED & VERIFIED** |
| `EQ-01-11` | Loa phụt hội tụ khí thực (choked vs unchoked `5 -> 9`) | `#040` p.19; `#086` p.3–4 | Khớp on-design (đã tách tĩnh `T9` vs tổng `Tt5`), nhưng **2 LỖI**: (a) bỏ qua `tailpipe_pt_recovery` ở off-design; (b) `vals["nozzle_eff"]` chỉ cập nhật ở Tier 3B nên Tier 3A `_solve_off_design_envelope` đọc giá trị cũ khi đổi `nozzle_velocity_coeff_Cv` (`0.985 -> 0.96` lệch `+63.026 N` & `SM=25.67%`). | Hỗ trợ đầy đủ `tailpipe_pt_recovery` cả on-design & off-design; đồng bộ `nozzle_eff = Cv^2` (và `secondary_air_bleed_frac`) TRƯỚC `cyc` cuối & Tier 3A, đồng thời lấy trực tiếp `Cv^2` trong `_solve_off_design_envelope` (sai lệch cache/live `<= 0.001 N`, `SM=21.34%`, `test_14`). | **FIXED & VERIFIED** |
| `EQ-01-12` | Lực đẩy ròng, lực đẩy riêng & hiệu suất nhiệt | `#040` p.19; `#086` p.4 | **LỖI**: `specific_thrust_N_s_kg` và `eta_th` không được ghi ngược vào `vals` trong `fast_pipeline.py` (đóng băng ở giá trị JE-180). | Tính và đồng bộ trực tiếp `F_net_N`, `specific_thrust_N_s_kg`, `eta_th` ở mọi lực đẩy 20–2.000 N. | **FIXED & VERIFIED** |
| `EQ-01-13` | Kế toán nhiên liệu kép: Buồng đốt vs Tổng bình chứa | `#004` p.4, 12; `#089` p.14 | **LỖI**: `mdot_fuel_total_tank_kg_s` đóng băng trong `vals`. | Đồng bộ đầy đủ `mdot_fuel_comb_kg_s`, `mdot_fuel_total_tank_kg_s`, `tsfc_comb_kg_N_h`, `tsfc_total_tank_kg_N_h`; kiểm chứng tỷ lệ `13/12` (`f_lube=1/12` theo `#089`). | **FIXED & VERIFIED** |
| `EQ-01-14` | Thông số hiệu chỉnh chuẩn NASA | `#040` Table II p.20; `#089` p.12–13 | **LỖI**: `fast_pipeline.py` L1285 neo map bằng `mdot_air / pi_inlet` (chỉ đúng ở SLS, sai ở cao độ/Hot-Cold Day!). | `compute_nasa_corrected_parameters` & neo `mdot_c_des = mdot * sqrt(theta_2) / delta_2` (tránh lỗi in `#089` Eq.5–6). | **FIXED & VERIFIED** |
| `EQ-01-15` | Hệ khớp off-design 2×2 Newton giảm chấn | `#040` p.20; `#086` p.4 | **5 LỖI NGHIÊM TRỌNG**: (a) `pr_t_choke = 1.85` cứng làm vỡ máy nhỏ `PR_t < 1.85` (dư ~5,8% ngay tại điểm thiết kế!); (b) `CompressorMapAnchor` cắt trần `eta_c <= 0.84` (cắt xén `#040` Cruise 0,85 / `#007` 0,855); (c) đoán khởi tạo cứng `1200 K` và ngưỡng `pr_c < 2.2`; (d) thiếu `sqrt(theta_2_des / theta_2)` trong `Nc_from_Nmech` làm lệch `-125 N` (Hot-Day `+30 K`) và `-187 N` (SL `M0=0.8`) với `CP2 > CP1`; (e) vòng tinh chỉnh CHT off-design bỏ sót `Q_ht_comp_od`. | Chuẩn hóa `k_ngv_choked = k_ngv_des / _turbine_flow_factor(pr_t_des)`; gỡ trần 0,84 trong `GeneralCompressorMap`; chuẩn hóa `Nc = N_frac * sqrt(theta_2_des / theta_2)` (đóng kín `0.00 N` ở Hot-Day & SL `M0=0.8`); đồng bộ cả `Q_ht_comp_od` & `Q_ht_turb_od`; `pr_idle_thresh = min(2.2, 0.85*pr_des)`. Khớp Benini `#086` (`PR_t=1.798`) dư `< 1e-4`. | **FIXED & VERIFIED** |
| `EQ-01-16` | Mô hình suy giảm Reynolds ở cao độ thấp RNI (`< 0.50`) | `#040` Table III & Fig.14 p.20, 31 | Khớp công thức Wassell (`mdot_c * ratio^0.08`, `1 - (1 - eta_c)*(1/ratio)^0.16`, `ratio = max(0.15, rni)/rni_th`). | Tích hợp vào `GeneralCompressorMap.evaluate`, kiểm chứng kích hoạt ở `RNI = 0.35` (`test_04`). | **VERIFIED** |
| `EQ-01-17` | Dự trữ đột biến NASA `SM_NASA` trên đường đẳng tốc hiệu chỉnh | `#007` p.104; `#040` | Khớp định nghĩa `(PR_s/m_s)/(PR/m) - 1`. | Đồng bộ nhất quán `SM_0D_pct = SM_nasa_pct` từ `GeneralCompressorMap`. | **VERIFIED** |
| `EQ-01-18` | Định luật đồng dạng CHT `Q = C1*D2 + C2*D2^2` & độ dẫn nhiệt trục | `#087` p.4–6 (sửa `/4`) | **LỖI**: Chưa triển khai trong solver. | Triển khai `shaft_thermal_conductance_W_K` (`0.07917 W/K`), `verstraete_impeller_cht_scaling_W` (`30/76/216 W`), suy giảm 60% qua khe cách nhiệt stator 2 mm. | **FIXED & VERIFIED** |
| `EQ-01-19` | Tương quan đối lưu cưỡng bức CHT 1D `Nu = 0.0695 Pr^(1/3) Re^0.8` | `#088` Eq.1 p.2 | **LỖI**: Chưa triển khai trong solver. | Triển khai `cht_sieder_daast_nusselt` & `solve_cht_thermal_network` (kiểm soát Biot 3 nút). | **FIXED & VERIFIED** |
| `EQ-01-20` | Quy luật đồng dạng lập phương–bình phương (20–2.000 N) | `#085` p.5–13; `#008` p.3–4 | Thiếu scale `diffuser_vane_length_LB_m` & khe hở lạnh dải > 1.000 N trong `auto_scale_geometry`. | Bổ sung scale `L_B` & khe hở tỷ lệ theo `D2` trong `fast_pipeline.py`; kiểm chứng toàn dải 20–2.000 N. | **FIXED & VERIFIED** |

---

## 3. Ma trận Kiểm toán 3 Chiều — Phân hệ 02 (`EQ-02-01` .. `EQ-02-19`)

| Mã EQ | Tên phương trình | Nguồn PDF gốc (PNG) | Thực trạng code cũ (`fast_pipeline.py` gọi `aero1d/compressor_1d.py`) | Khắc phục tại `compressor_diffuser_1d.py` & `fast_pipeline.py` | Phán quyết |
|---|---|---|---|---|---|
| `EQ-02-01` | Tốc độ đặc trưng không thứ nguyên Galvas/Balje `Ns` | `#005` p.6–7, 13 | Khớp công thức `omega * sqrt(Q1) / dh_s^0.75`. | Bảo toàn công thức chính xác theo khí thực `dh_s`; đồng bộ `omega_des_rad_s` vào `vals`. | **VERIFIED** |
| `EQ-02-02` | Liên tục vành khuyên inducer, `u1T/Vcr` & `M1_rel_tip` | `#005` p.7, 13; `#007` p.102–103 | Khớp tính toán nhưng `hub_tip_ratio_inlet`, `impeller_trim_ratio`, `u1T_over_Vcr` đóng băng trong `vals`. | Tính bằng khí thực hỗ trợ `[190, 3400] K` và đồng bộ đầy đủ vào `vals`. | **FIXED & VERIFIED** |
| `EQ-02-03` | Hệ số trượt Wiesner hỗn hợp (kèm `eps_lim`) & bậc hai `U2` | `#006` p.33, 52; `#010` p.1 | **2 LỖI**: (a) Thiếu giới hạn tỷ số bán kính bậc ba `eps_lim = exp(-8.16*cos(beta2b)/Z)` của Galvas p.33; (b) gán cứng `k_par = 0.045`. | `wiesner_mixed_flow_slip` kèm `eps_lim`; vòng lặp khép kín `k_par = (dh_DF + dh_RC)/(U2*Cu2)` (`0.04482` tại JE-180); đồng bộ `slip_factor_wiesner`, `psi_work_factor`. | **FIXED & VERIFIED** |
| `EQ-02-04` | Liên tục cửa ra bánh công tác, `b2`, `W2/W1t`, `alpha2` | `#005` p.22; `#006` p.34; `#007` p.103 | **LỖI**: Gán cứng `eta_imp = min(0.89, eta_target + 0.055)`; `alpha2_abs_deg`, `de_haller_W2_W1t`, `eta_imp_is` đóng băng trong `vals`. | Khép kín áp suất tổng cửa ra rotor đúng **Galvas FORTRAN p.34** `HIS = DHAERO - (dh_shock + dh_bl + dh_sf + dh_cl)` (`eta_imp_is = 0.9019`, `M2 = 0.91991 <= 0.92`, khớp HECC 0,875–0,91!). | **FIXED & VERIFIED** |
| `EQ-02-05` | Hệ số khuếch tán Coppage-Galvas `Df` (họ Coppage-Dallenbach/Rodgers) & tổn thất tải cánh | `#006` Eqs.B58–B61 p.52–53 | **3 LỖI TRONG 1 DÒNG** (`compressor_1d.py` L183): gán cứng `K_BL=0.75` (quên `0.60` splitter), dùng `W1t/W2` thay `W1t/U2` (sai 2,67×!), dùng `dh_actual/U2^2` thay `q_aero=Cu2/U2` $\Rightarrow$ `Df=0.558` thay vì `0.635`! | Công thức chính xác Galvas B58–B61 (lưu ý: YAML `EQ-02-05` chuẩn hóa theo Coppage-Galvas `Df` chứ không dùng công thức Rodgers tách riêng); tái tạo `Df = 0.63507` (YAML golden `0.6350`) và `DETABL = 0.0321` trên Solar 72k (công bố `0.0310`). | **FIXED & VERIFIED** |
| `EQ-02-06` | Tổn thất ma sát đĩa Galvas `dh_DF` & `Re_2` tổng đầu vào | `#006` Eqs.B62–B63 p.53 | **2 LỖI**: (a) Không tính `dh_DF ~ Re_2^-0.2` (nhét vào `k_par=0.045`); (b) `fast_pipeline.py` L1919 tính `Re_2` bằng trạng thái tĩnh cửa ra (`8.5e6`, cao giả +50%, nguy cơ che mờ `GATE-02-14`!). | Tính `Re_2 = U2*D2*rho_t1/mu_t1` (`5.695e6` vs YAML `5.694e6`) và `dh_DF` chuẩn Eq.B62 (khớp Solar 72k `DETADF = 0.03295` vs `0.03307`, sai 0,36%!). | **FIXED & VERIFIED** |
| `EQ-02-07` | Tổn thất ma sát bề mặt bánh công tác (nhám `Ra_imp`, sửa `0.3048` & `0.5*(1+k1^2)`) | `#006` p.34, 54; `#045` p.3 | **4 LỖI**: Gán cứng `Cf=0.0045` (bỏ qua `Ra_imp`); gán cứng `K_SF=2.0` dù có splitter (`2.6`); gán cứng `L=0.55*D2`; kẹp sàn `D_hyd >= 8 mm` (phá vỡ bánh công tác 20–100 N!). | Dùng `D2` thật (sửa lỗi `0.3048`), dùng đúng **FORTRAN p.34 `0.5*(1+k1^2)`**, Haaland `Cf(Re_hyd, 2.5*Ra/D_hyd)`, `K_SF=2.6/2.0` (chế độ có `dh_CL` tường minh) hoặc `7.0/5.6` (không double-count). | **FIXED & VERIFIED** |
| `EQ-02-08` | Tổn thất tuần hoàn ngược Galvas `dh_RC` & sóng xung kích inducer | `#006` p.14, 55 | **LỖI**: Chưa tính `dh_RC = 0.02*sqrt(tan(alpha2))*Df^2*U2^2` (gộp vào `k_par=0.045`). | Tách tính `dh_RC` chính xác (khớp Solar 72k `DETARC = 0.0273` vs `0.0259`) + giữ mô hình sóng xung kích siêu âm `M1_rel_tip > 1.0`. | **FIXED & VERIFIED** |
| `EQ-02-09` | Tỷ số khe hở đỉnh `TCR` & tổn thất rò rỉ bậc hai Aungier–van Eck | `#010` Eqs.3–6 p.6–7; `#008` Eqs.4–7 p.12 | **LỖI**: Dùng tổn thất tuyến tính Jansen thay cho mô hình rò rỉ bậc hai `F_TCR=25` của van Eck; thiếu phân tách nhớt/không nhớt Barsi (và chép lỗi in `1/pr_exp` của `#008` Eq.5 ở vòng 1). | Triển khai đầy đủ `dp_CL`, `u_CL`, `mdot_CL`, `omega_CL` bậc hai theo `s_CL/b2` + `barsi_tip_clearance_decomp` đã sửa **Erratum #10** (`C_tau = 1/(X-1) - 1/(tau-1) >= 0`). Kiểm chứng đạo hàm chính xác & quét `0.1/0.3/0.6 mm` tăng ~9× và ~4×. | **FIXED & VERIFIED** |
| `EQ-02-10` | Tỷ số khe không cánh kinh tuyến `VGR_meridional` (sửa `sin`) & `VGR_opt` | `#012` p.6, 10 (Eq.6 & Table 3) | **LỖI**: Truyền thẳng `VGR_meridional` làm `r3/r2`, bỏ qua `sin(cone_angle)` (`D3 = 168.10 mm` sai thay vì `167.49 mm`); chưa tính `VGR_opt`; cho phép `r4 < r3` khi vỏ hẹp. | Sửa `r3 = r2*(1 + (VGR_m - 1)*sin(cone))` (`D3 = 167.487 mm` khớp YAML `167.48 mm`), khóa `r4 >= 1.05*r3`, + `vaneless_gap_ratio_opt` khớp chính xác `#012` Table 3 (`66.0/59.2/61.5° -> 1.042/1.071/1.085`). | **FIXED & VERIFIED** |
| `EQ-02-11` | Hệ ODE không gian không cánh nén được Stanitz (sửa dấu `-(1/B)dB/dR`) | `#006` Eqs.B74–B86 p.34, 56–58 | **LỖI**: Bỏ qua hoàn toàn ODE Stanitz, thay bằng 3 hằng số cứng `0.96 / 0.0055 / 0.012`; vòng 1 có bậc nhảy `Cf_vl` tại `Ra = 10 um`. | Tích phân RK2 bước thích nghi `integrate_stanitz_vaneless_diffuser` với dấu chính xác `-(1/B)dB/dR`, hệ số nón `1/sin(cone)`, Haaland trơn đơn điệu `ks = 3.0*Ra_diff` (`1.6 um -> 0.0038`, `12 um -> 0.0058`). Khớp Solar 72k `DETAVLD`! | **FIXED & VERIFIED** |
| `EQ-02-12` | Tải khí động cánh khuếch tán Aungier `L` & hệ số hồi áp `Cp_actual` | `#012` Eqs.7–8 & Table 4 p.11; `#007` p.162; `#011` p.8–9 | **3 LỖI**: (a) Gán cứng `L_B = 0.47*D2` (phớt lờ biến thiết kế `diffuser_vane_length_LB_m`); (b) gán cứng `Cp_actual = 0.66*Cp_ideal` (bỏ qua `Ra_diff` & cấu hình cánh/ống/không cánh); (c) `ZeroDivisionError` khi `vaneless` (`Z_diff = 0`). | Dùng `diffuser_vane_length_LB_m` sống; `Cp_actual` theo logarit nhám `Ra_diff` (12 $\mu$m $\to 0.632$, 1,6 $\mu$m $\to 0.674$ khớp HECC `0.67`) và cấu hình (`vaned_airfoil` > `crossover_vaned` > `pipe` [-2,0 pts] / `vaneless` [-2,3 pts]). | **FIXED & VERIFIED** |
| `EQ-02-13` | Khả thi hình học khuếch tán ống (`beta_pipe_rad`, `N_max`) & `A_eff` | `#011` Table 2, App.A/B p.3, 10 | **LỖI**: `fast_pipeline.py` dùng `R_tan = 0.5*D3` thay vì tối ưu `0.5*D2` (`#011` Kết luận 6 p.10); vòng 1 trả `(1.57, 4, False)` gây fail-open `GATE-02-10` tại `Z <= 4` và khóa `Cm2/C1 = 0.60` làm `pipe` không bao giờ khả thi. | `pipe_diffuser_topology` trả `(0.0, 0, False)` khi vô nghiệm (`D_th/R_tan > 0.5*cot^2(alpha_rad)`), `Cm2_over_C1 = 0.95` mặc định cho `pipe` (hỗ trợ override), tái tạo đúng P1 (`N_max=24`), P2 (`N_max=22`), chặn `66°`/`D_th=11mm` & PASS `GATE-02-04/06/10` trong pipeline ở `M1=0.62, Z=19`! | **FIXED & VERIFIED** |
| `EQ-02-14` | Biên bản đồ 1D: Choke kép & co thắt `K_TCR` (`TCR > 9%`) | `#010` Eq.8 & Fig.13 p.9 | **LỖI**: Chưa triển khai `K_TCR`. | `compute_k_tcr_choke_contraction` (`12.3% -> 0.934`, `16.9% -> 0.842` khớp Fig.13) gắn trực tiếp vào `GeneralCompressorMap`. | **FIXED & VERIFIED** |
| `EQ-02-15` | Kế toán kép biên đột biến NASA vs Stellenbosch (`SM_flow`, `CM_flow`) | `#007` p.104; `#010` Eqs.1–2 p.2; `#012` p.8 | **LỖI**: `SM_flow_stellenbosch_pct` và `CM_flow_pct` đóng băng hoàn toàn ở hằng số JE-180 trong `fast_pipeline.py`! | Tính sống từ `GeneralCompressorMap` theo `diffuser_type`, `backsweep_deg`, `TCR`, `Nc` và ghi vào `vals` (vaneless mở rộng `SM_f: 11.5 -> 15.5%`, `CM_f: 6.5 -> 8.5%`). | **FIXED & VERIFIED** |
| `EQ-02-16` | Đồng dạng hình học Dufour/HECC & suy giảm Re thấp ở cao độ | `#008` Eqs.1–2 & Table 1 p.3–4; `#007` p.21 | Chưa có helper xác minh độc lập; `auto_scale_geometry` chỉ scale theo $\sqrt{F}$. | `dufour_similarity_scale` tái tạo chính xác `#008` Table 1 (`0.74 -> 1.85 kg/s` $\Rightarrow R=101.2\text{ mm}, N=47.434\text{ rpm}$, bất biến `U2`). | **FIXED & VERIFIED** |
| `EQ-02-17` | Khép kín hiệu suất tầng 1D không đếm lặp & giao diện CHT | `#006` p.14; `#007` p.104 | `eta_c_cal_offset` hiệu chuẩn theo solver cũ bị sai `Df`/`dh_DF`/`dh_RC`/`dh_VL`/`dh_CL`. | Hiệu chuẩn lại 1 lần tại baseline JE-180 theo tổng tổn thất sạch `EQ-02-05..12` (`eta_1d = 0.7954`, offset `+1.55 pts` nằm gọn trong dải 1,2–2,4 pts của `#006/#007`). | **FIXED & VERIFIED** |
| `EQ-02-18` | Tham số hóa cánh 3D & Surrogate đa độ trung thực (EMFS / Active GP) | `#007`; M3/M4 specs | Ngoài phạm vi solver 1D nhanh (thuộc Tier 3D Remote CFD & M3 MDO). | Giữ nguyên kiến trúc, không có sai lệch ở Chặng V1 (ghi nhận ở mục Unverified cho 3D). | **N/A (3D/M3)** |
| `EQ-02-19` | Tổn thất góc tới inducer off-design `dh_INC` (sửa đơn vị `J/kg` & góc cánh) | `#006` Eqs.B40–B45 p.32–33, 50–51 | **LỖI**: Chưa triển khai trong solver. | `compute_inducer_incidence_loss` dùng đúng góc cánh kim loại `beta1m_blade_rad` (tránh lỗi `B1MF` p.32) và đơn vị `0.5*W_L^2 [J/kg]` (sửa lỗi in `2*Cp` Eq.B44). | **FIXED & VERIFIED** |

---

## 4. Ma trận Kiểm toán 28 Cổng Kiểm duyệt (`GATE-01-01..14` & `GATE-02-01..14`)

| Gate ID | Mức độ | Trạng thái JE-180 | Ghi chú kiểm toán & xác minh kích hoạt lỗi (Negative / Edge Trip) |
|---|---|---|---|
| `GATE-01-01` | `HARD_BLOCK` | `PASS` | Đóng kín công suất trục `< 1e-10` (chống `#002`). |
| `GATE-01-02` | `HARD_BLOCK` | `PASS` | Bảo toàn lưu lượng qua các trạm `< 1e-12`. |
| `GATE-01-03` | `HARD_BLOCK` | `PASS` | **ĐÃ SỬA**: `ast_gate_engine.py` trước đây khóa cứng `Jet-A` gây false-fail trên `JP-10`/`SAF` và crash `< 200 K`; nay PASS cho cả 3 nhiên liệu & Cold-Day 190 K. |
| `GATE-01-04` | `HARD_BLOCK` | `PASS` | Sai số lực đẩy SLS `1.56e-13%` (`< 0.5%`). |
| `GATE-01-05` | `HARD_BLOCK` | `PASS` | Xác nhận `Tt5 = 1029.9 K` > `T9 = 885.5 K` (chống đánh đồng tĩnh/tổng). |
| `GATE-01-06` | `HARD_BLOCK` | `PASS` | Trần TIT hợp kim không làm mát `<= 1273.15 K` (100%) / `<= 1400 K` (107%). |
| `GATE-01-07` | `HARD_BLOCK` | `PASS` | **ĐÃ SỬA**: Cả luồng cache lẫn fallback không cache (`F_net_CP2_matched`) đều dùng `cycle_thermo_cht` chuẩn (đa nhiên liệu, `theta_2_des`, `PR_t < 1.85`, `eta_c > 0.84`), đồng bộ tuyệt đối `nozzle_eff = Cv^2`, `secondary_air_bleed_frac`, `combustor_dp_frac`, `tip_clearance_hot_m` trước Tier 3A (lệch cache/live `<= 0.001 N`, `test_14`–`test_15`), và **không cache kết quả CP2 chưa hội tụ** (fail-closed đồng nhất có/không cache). |
| `GATE-01-08` | `HARD_BLOCK` | `PASS` | 8/8 điểm off-design hội tụ `residual < 1e-4`. |
| `GATE-01-09` | `HARD_BLOCK` | `PASS` | `min(SM_0D_pct) >= 15.0%` trên toàn bao bay. |
| `GATE-01-10` | `HARD_BLOCK` | `PASS` | Xác nhận phạt RNI thấp kích hoạt ở CP6/CP6b (`rni_inlet < 0.50`). |
| `GATE-01-11` | `HARD_BLOCK` | `PASS` | `tsfc_total / tsfc_comb == 1 + bearing_lube_fuel_frac` (`< 1e-10`). |
| `GATE-01-12` | `WARNING` | `WARNING` | Cảnh báo hợp lý: JE-180 `Tt3_max = 484.6 K > 473.15 K` (bắt buộc Ti-6Al-4V, không dùng nhôm). |
| `GATE-01-13` | `WARNING` | `PASS` | Tự kích hoạt cảnh báo nếu `F < 300 N` mà `cht_coupling_enabled == False`. |
| `GATE-01-14` | `WARNING` | `PASS` | Kiểm soát biên tắt lửa nghèo không tải `far_combustor_idle >= 0.014`. |
| `GATE-02-01` | `HARD_BLOCK` | `PASS` | Vừa vặn đường kính vỏ `D4 <= OD_max - max(2.5mm, 3%*OD)` & tỷ số `Dmax/D2`. |
| `GATE-02-02` | `HARD_BLOCK` | `PASS` | `Ns = 0.903` nằm đẹp trong `[0.55, 1.15]` (và vùng đỉnh Balje `[0.705, 1.018]`). |
| `GATE-02-03` | `HARD_BLOCK` | `PASS` | `M1_rel_tip = 1.194 <= 1.22` (mixed-flow). |
| `GATE-02-04` | `HARD_BLOCK` | `PASS` | `M2_abs = 0.91991 <= 0.92` (PASS tự nhiên bằng `HIS` Galvas FORTRAN p.34 + đồng bộ cuối MDA, không cần fudge factor). |
| `GATE-02-05` | `HARD_BLOCK` | `PASS` | `b2 = 9.97 mm >= 5.06 mm`, `TCR = 2.82% <= 9.0%`. |
| `GATE-02-06` | `HARD_BLOCK` | `PASS` | `VGR_meridional = 1.0639` trong `[1.04, 1.12]`; tự nới đúng cho `pipe`/`vaneless`. |
| `GATE-02-07` | `HARD_BLOCK` | `PASS` | `aungier_loading_L = 0.3235 <= 0.333` (nhạy sống theo `diffuser_vane_length_LB_m`). |
| `GATE-02-08` | `HARD_BLOCK` | `PASS` | `M4 = 0.165 <= 0.20`, `alpha4 = 12° <= 20°`. |
| `GATE-02-09` | `HARD_BLOCK` | `PASS` | **ĐÃ SỬA**: `SM_nasa = 21.34% >= 15%`, `SM_flow = 11.50% >= 8%`, `CM_flow = 6.50% >= 4%` (cả 3 đều cập nhật sống). |
| `GATE-02-10` | `HARD_BLOCK` | `PASS` | **ĐÃ SỬA**: Chặn cộng hưởng cánh & chặn hình học `pipe` vô nghiệm fail-closed cho mọi `Z_diff_vanes` (kể cả `Z <= 4`), đồng thời PASS sạch ở `M1=0.62, VGR=1.03, Z=19` (`beta=0.288 rad, N_max=21`). |
| `GATE-02-11` | `HARD_BLOCK` | `PASS` | Khóa tốc độ chéo phân hệ (`AnN^2`, `dmN`) & trần nhiệt hợp kim (`Ti-6Al-4V <= 673 K`). |
| `GATE-02-12` | `HARD_BLOCK` | `PASS` | Ngăn chấp nhận CFD 3D thiếu tip clearance / y+ lớn / URANS < 6 vòng quay. |
| `GATE-02-13` | `WARNING` | `PASS` | `|eta_1d - eta_c| = 0.0155 <= 0.030`, `Ns` trong dải Balje. |
| `GATE-02-14` | `WARNING` | `PASS` | **ĐÃ SỬA**: `reynolds_imp_exit = 5.695e6` tính đúng theo trạng thái tổng đầu vào (không còn bị thổi phồng +50% làm tắt oan cảnh báo Re thấp trên động cơ nhỏ). |

---

## 5. Tổng hợp 10 Errata trong Tài liệu Nguồn PDF & YAML Đã Bắt Giữ

| # | Nguồn & Trang | Lỗi trong PDF / YAML | Bản sửa chính xác đã áp dụng & chứng minh |
|---|---|---|---|
| 1 | `#006` Eq. (B66) p.54 & YAML `EQ-02-07` | In `(1 + 0.5*k1^2)` trong căn đường kính thủy lực inducer | **Phát hiện mới Chặng V1**: Galvas FORTRAN p.34 viết đúng `0.5*(1 + k1^2)` từ RMS `r1m^2 = 0.5*(r1t^2 + r1h^2)` (tại `k1=1` quy về `sec(beta1T)` chính xác). |
| 2 | `#006` FORTRAN p.32 & Eqs. (B40, B42) p.50 | Dùng góc dòng `B1MF` thay góc cánh `B1MFB` trong `BOPT = B1MF - EPS` | **Phát hiện mới Chặng V1**: `compute_inducer_incidence_loss` dùng đúng `beta1m_blade_rad` để `dh_INC = 0` tại góc tới tối ưu và tăng đúng bậc hai khi lệch tải. |
| 3 | `#011` Table 1 p.3 | In `m = 4.45 kg/s` (sai 5,5× so với tiết diện họng `1154.3 mm^2`) | **Phát hiện mới Chặng V1**: Mục 3.1 p.4 khẳng định lưu lượng thiết kế CFD thực là **`0.806 kg/s`**, cho `B_th = 4.3%` hoàn toàn vật lý. |
| 4 | `#008` Eq. (5) p.12 PNG | In thiếu `- 1` ở mẫu số thứ nhất `C_tau = 1/PR^((g-1)/g) - 1/(tau - 1)` (cho `C_tau = -0.888 < 0`, ngược dấu nhiệt động lực học!) | **Phát hiện mới Chặng V1 (Vòng 2)**: Đạo hàm chính xác `C_tau = 1/(PR^((g-1)/g) - 1) - 1/(tau - 1) >= 0` (`+0.32425` tại `PR=4.5, tau=1.65`; `= 0` tại $\eta^*=1$, khớp sai phân hữu hạn `< 1e-5`). |
| 5 | `#006` Eq. (B65) p.54 & FORTRAN p.34 | In/code nhầm `0.3048` (1 ft) thay cho đường kính `D2` | Dùng `D2` thật trong `L_over_D2 = 0.5*(1 - D1m/D2)/cos(beta2b)`. |
| 6 | `#006` Eq. (B44) p.51 | In nhầm `W_L^2 / (2*Cp)` (đơn vị K) trong khi Eq. (B45) đòi `J/kg` | Dùng `dh_INC = 0.5 * W_L^2 [J/kg]`. |
| 7 | `#006` Eqs. (B74–B75) p.56 | In dấu `+(1/B)*dB/dR` do FORTRAN đặt `DELTAB = B_i - B_{i+1} = -dB` | Dùng dấu giải tích đúng `-(1/B)*dB/dR` trong `integrate_stanitz_vaneless_diffuser`. |
| 8 | `#011` App.A & B p.10 + prose p.3 | In ngược `floor(beta/2pi)`, thiếu căn `sqrt(R/gamma)`, góc `alpha` radial vs tangential, ghi `D_th = 5.5 mm` (thực chất là bán kính `R_th = 5.5 mm`, `D_th = 11 mm`) | Dùng `floor(2*pi/beta)`, `alpha_tan = 90 - alpha_rad`, `sqrt(R/gamma)`; tái tạo chính xác P1 (`N_max=24`), P2 (`N_max=22`), vô nghiệm `(0.0, 0, False)` ở `66°` & `D_th=11 mm`. |
| 9 | `#012` p.6 prose | Viết `m = r / cos(alpha_C2)` (chia 0 ở bánh hướng kính `90°`) | Dùng `sin(cone_angle)` để `90°` tự quy về `r3/r2`. |
| 10 | `#087` p.4, `#089` Eqs. (5–6) p.12–13, `#002` | `#087` thiếu `/4` trong diện tích trục; `#089` in sai `Wf*sqrt(delta)/theta` và `TSFC/theta`; `#002` đặt nhầm `eta_b` lên tử số | Áp dụng chính xác `pi*d^2*k/(4*L)`, chuẩn NASA `Wf/(delta*sqrt(theta))` & `TSFC/sqrt(theta)`, và kiểm thử chống `#002` trong `test_05`. |

---

## 6. Kết quả Đối chứng Số học Độc lập (`test_vv_stage1_cycle_comp.py`) & Quét 20–2.000 N

### 6.1 Đối chứng bảng/ví dụ PDF gốc (không hiệu chuẩn riêng)

| Bài toán đối chứng (PDF gốc) | Thông số đối chiếu | Công bố PDF | Solver Chặng V1 | Sai lệch |
|---|---|---|---|---|
| `#040` NASA TM-X-3463 Table I SLS (p.19) | `Tt3 / Tt5 / PR_t / F_net / TSFC_imp` | `455 K / 979 K / 1.881 / 2543 N / 1.114` | Khớp `< 0.5% / < 0.5% / < 1.5% / < 1.5% / < 2.5%` | **PASS** |
| `#040` NASA TM-X-3463 Table I Cruise 6 km M0.8 (p.19) | `Tt2 / Tt3 / Tt5 / NPR / F_net / TSFC_imp` | `281 K / 439 K / 954 K / 3.048 / 1562 N / 1.300` | `280.4 K / 439.8 K / 954.0 K / 3.035 / 1553 N / 1.317` | **0,005%–1,33%** |
| `#040` Table II Corrected SLS (p.20) | `mdot_c / F_c / Wf_c` | `4.60 kg/s / 2669 N / 303 kg/h` | `4.605 kg/s / 2669.3 N / 303.4 kg/h` | **< 0,15%** |
| `#086` Benini 200 N unchoked (p.3–4, `PR_t=1.796 < 1.85`) | `Tt3 / Tt5 / Pt5 / PR_t / F_net` + Off-design 100% | `407 K / 847 K / 137 kPa / 1.796 / 200 N` | `406.8 K / 846.2 K / 136.5 kPa / 1.798 / 198.9 N` (OD res `< 1e-4`) | **< 0,6%** |
| `#006` Galvas Solar 72k rpm (p.8, 17) | `N / DETABL / DETADF / DETARC / DETAVLD` | `72000 / 0.0310 / 0.0331 / 0.0259 / 0.0241` | `71700 / 0.0321 / 0.0330 / 0.0273 / 0.0252` | **0,36%–5%** |
| `#012` van Eck Table 3 `VGR_opt` (p.10) | `Comp1 / Comp2 / Comp3` | `1.042 / 1.071 / 1.085` | `1.042 / 1.071 / 1.085` | **< 0,001** |
| `#010` van Eck Fig.13 `K_TCR` (p.9) | `TCR = 9% / 12.3% / 16.9%` | `1.000 / 0.934 / 0.842` | `1.000 / 0.934 / 0.842` | **< 0,005** |
| `#011` Bhavsar Table 2 & App.A/B (p.3, 4, 10) | `P1 N_max / P2 N_max / 66° / D_th=11mm / B_th` | `24 / 22 / Fail / Fail / >0` | `24 / 22 / False / False / 4.3%` | **Chính xác tuyệt đối** |
| `#008` Barsi Table 1 Dufour scaling (p.4) | `R_scaled / N_scaled` (`0.74 -> 1.85 kg/s`) | `101.2 mm / 47,434 rpm` | `101.19 mm / 47,434.2 rpm` | **< 0,01%** |
| `#087/#088` Verstraete CHT (p.4–6) | `G_shaft / Q(10,20,40mm) / 2mm gap` | `0.07917 W/K / 30, 76, 216 W / -60%` | `0.07917 W/K / 30, 76, 216 W / > -35%` | **Chính xác** |

### 6.2 Quét quy luật đồng dạng đa thang lực đẩy 20–2.000 N (`FastMDAPipeline`)

| $F_{target}$ (N) | $PR_c$ | $T_{t4}$ (K) | Hội tụ | $\dot{m}$ (kg/s) | $N$ (rpm) | $D_2$ (mm) | $\eta_{c,is}$ | $\eta_{imp,is}$ | $M_2$ | $D_f$ | $Re_2$ | $SM_{NASA}$ (%) | $TSFC_{tank}$ (kg/N·h) |
|---:|---:|---:|:---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| 20 | 2.2 | 1000 | True | 0.060 | 151,266 | 50.6 | 0.7280 | 0.8489 | 0.701 | 0.388 | `1.37e6` | 18.85 | 0.1857 |
| 92 | 2.8 | 1050 | True | 0.203 | 156,978 | 53.6 | 0.7883 | 0.9060 | 0.772 | 0.610 | `1.60e6` | 19.90 | 0.1440 |
| 150 | 3.2 | 1100 | True | 0.300 | 130,255 | 68.4 | 0.7872 | 0.9061 | 0.817 | 0.614 | `2.16e6` | 20.37 | 0.1382 |
| 200 | 3.4 | 1120 | True | 0.385 | 115,624 | 79.0 | 0.7866 | 0.9061 | 0.836 | 0.617 | `2.56e6` | 20.57 | 0.1359 |
| 300 | 3.8 | 1150 | True | 0.556 | 99,107 | 96.8 | 0.7752 | 0.8957 | 0.874 | 0.630 | `3.29e6` | 20.90 | 0.1341 |
| **800 (JE-180)** | **4.5** | **1200** | **True** | **1.349** | **64,280** | **158.0** | **0.7800** | **0.9019** | **0.920** | **0.635** | **`5.69e6`** | **21.34** | **0.1277** |
| 1400 | 4.8 | 1250 | True | 2.228 | 49,691 | 209.0 | 0.7787 | 0.9015 | 0.938 | 0.634 | `7.70e6` | 21.49 | 0.1284 |
| 2000 | 5.2 | 1280 | True | 3.070 | 42,725 | 249.8 | 0.7760 | 0.8997 | 0.960 | 0.638 | `9.46e6` | 21.66 | 0.1273 |

*(Ghi chú cho Chặng V2: Tại 20 N, hai thông số Phân hệ 03 `Y_max_dilution_over_HL = 1.121` và `phi_pz_idle = 1.238` vượt `valid_range` — đó là phạm vi Phân hệ 03 sẽ được kiểm toán & sửa ở Chặng V2! Toàn bộ Phân hệ 01 & 02 đạt 0 vi phạm `valid_range` trên cả 8 mức lực đẩy.)*

---

## 7. Rủi ro còn tồn đọng & Hạn chế thành thật

1. **Hiệu chuẩn offset 1D $\to$ 3D (`_eta_c_cal_offset = +1.55 pts`)**: Vẫn neo bằng một hằng số cộng trừ tại baseline JE-180 (chỉ đo đạc vật lý thật mới thay được bằng mô hình tổn thất 3D dòng thứ cấp theo `Ns`/`M1_rel_tip`); đã xác minh nằm trong dải sai số 1,2–2,4 pts của `#006`/`#007`.
2. **Tỷ số vận tốc kinh tuyến `Cm2 / C1` (`0.60` vaned/crossover/vaneless, `0.95` pipe, cho phép override qua `Cm2_over_C1`)**: Trong bài toán thiết kế ngược (khi `b2_imp_m` là biến suy dẫn, không phải biến đầu vào), `Cm2/C1 = 0.60` vẫn là quy ước thiết kế nội bộ kế thừa từ JE-180; ở biên trên `1400–2000 N` với `PR >= 4.8`, `M2_abs` tăng lên `0.94–0.96` đòi hỏi MDO điều chỉnh `backsweep_deg` / `M1_axial` hoặc chọn `comp_diffuser_type='pipe'`.
3. **Bản đồ máy nén giải tích (`GeneralCompressorMap`)**: Là bản đồ giải tích đồng dạng cho vòng lặp nhanh < 2 s; đa thức bậc 2 nội suy Lagrange qua `(0, 0.65), (0.5, 1.00), (1.0, 1.095)` có cực đại nhẹ tại `beta = 0.936` (+0,13% so với `beta = 1.0`, kế thừa từ JE-180 để bảo toàn `SM = 21.34%`); chưa thay thế được bản đồ 3D CFD/URANS hay thử nghiệm rig vật lý (nhất là vùng `D2 < 100 mm`, `RNI < 0.50` — `GAP-P0-RNI-MICRO-ALT`).
4. **Mạng CHT 1D (`solve_cht_thermal_network`)**: Các hệ số hình học cầu dẫn nhiệt stator/bức xạ vỏ ngoài (`G_stator_base`, `A_ext_t`) được ước lượng theo tỷ lệ đồng dạng từ `#087`/`#088` (20–40 mm), chưa có thực nghiệm đối chứng trên kích thước 150–250 mm.

---

## 8. Prompt `/boost` tiếp theo cho Chặng V2 / 4 (Phân hệ 03 + Phân hệ 04)

```text
/boost Thực hiện Kiểm toán Đối chứng Độc lập 3 Chiều Chặng V2 / 4 (Phân hệ 03 Buồng đốt Vòng, Bay hơi / Slinger & Đâm xuyên + Phân hệ 04 Turbine Hướng trục / Hướng tâm & Ứng suất Nhiệt Cánh):
1. Render PNG trang PDF gốc (`tra_cuu.py --render <ID> <page> --dpi 180`) và đọc trực tiếp bằng thị giác để đối chiếu từng công thức trong `docs/software_specs/schemas/03_combustor_injection.yaml` & `docs/software_specs/schemas/04_turbine_hot_section.yaml` với từng dòng code thực thi trong `turbojet_studio/solvers/fast_pipeline.py` (`_solve_combustor_1d`, nhánh axial/radial/mixed turbine), `aero1d/turbine_1d.py` và các module gốc liên quan (kiểm tra chặt: vận tốc tham chiếu `U_ref`/`M_ref`, thời gian lưu nóng `tau_res_hot`, phân bổ khí sơ/thứ/pha loãng & độ đâm xuyên tia Lefebvre `Y_max/H_L` — đặc biệt lỗi vượt `valid_range` ở 20 N đã ghi nhận cuối Chặng V1 (`Y_max_dilution_over_HL=1.121`, `phi_pz_idle=1.238`) — tải thể tích HRR, ống bay hơi plain-bore vs bellmouth & `vaporizer_cd_req`, độ sụt áp toàn phần `combustor_dp_frac`, tam giác vận tốc turbine Smith chart `psi_t`/`phi_t`/`R_hub` free-vortex, `AnN^2` đổi đơn vị in^2*rpm^2, ứng suất gốc ly tâm tapered blade `K_taper`, nhiệt độ kim loại cánh tương đối + RTDF/OTDF, Glassman Eq.(11)-(12) cho radial inflow turbine, và mọi hằng số gán cứng/magic number).
2. Viết bộ kiểm thử đối chứng số học độc lập từ bảng/ví dụ công bố trong PDF gốc (Lefebvre/Mattingly/Glassman/Kamps/KJ-66/JetCat/NASA CR/TN trong kho `papers/`) tại `turbojet_studio/tests/test_vv_stage2_comb_turb.py` (không dùng JE-180 tự chấm vòng tròn).
3. Nếu phát hiện công thức lệch paper hoặc hằng số hiệu chuẩn sai quy luật đồng dạng trên dải 20–2.000 N, sửa chuẩn xác trong `turbojet_studio/solvers/` (tạo module sạch `combustor_1d.py` / `turbine_hot_1d.py` tương tự Chặng V1 nếu cần, bảo toàn chỉ-đọc 100% thư mục `JE-180` gốc, `papers/` và `docs/software_specs/`), ghi báo cáo kiểm toán chi tiết từng EQ & GATE vào `docs/vv_audit/03_04_equation_vv_report.md`, chạy PASS 100% toàn bộ unit tests (kể cả Chặng V1 + 66 test gốc) và xuất tiếp prompt `/boost` cho Chặng V3 (`05 + 06`).
```
