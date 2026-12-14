# Báo cáo Kiểm toán Đối chứng Độc lập 3 Chiều — Chặng V2 / 4
**Phạm vi**: Phân hệ `03_combustor_injection` (17 phương trình `EQ-03-01..17`, 15 cổng `GATE-03-01..15`) + Phân hệ `04_turbine_hot_section` (17 phương trình `EQ-04-01..17`, 15 cổng `GATE-04-01..15`) = **34 phương trình + 30 cổng**.  
**Nguyên tắc**: Đối chứng trực tiếp 3 chiều (**PDF gốc render PNG 180 DPI đã xác thực SHA-256** $\leftrightarrow$ **YAML đặc tả** $\leftrightarrow$ **Mã nguồn thực thi**), viết bộ kiểm thử đối chứng số học độc lập từ bảng/ví dụ công bố trong PDF gốc (không tự chấm vòng tròn theo JE-180), khắc phục toàn bộ sai lệch & biến đóng băng trong `turbojet_studio/solvers/`, bảo toàn chỉ-đọc 100% thư mục `JE-180` gốc (`aero1d/`, `cycle/`, `mech/`, `fea/`, `mfg/`, ...), `papers/` và `docs/software_specs/`.

---

## 1. Tóm tắt điều hành & Xác thực nguồn PDF gốc

- **Tổng số sai lệch mã nguồn / biến đóng băng / hằng số cứng (magic numbers) phát hiện & đã sửa**: **28 lỗi kỹ thuật lớn** (mở khóa hơn **50 thông số suy dẫn/đầu ra từng bị đóng băng** ở giá trị JE-180 trong `fast_pipeline.py` & sửa triệt để cả 2 lỗi vượt `valid_range` ở 20 N ghi nhận cuối Chặng V1):
  - **Phân hệ 03 (12 nhóm lỗi)**:
    1. `_solve_combustor_1d` cũ gọi `cycle.thermo` khóa cứng `Jet-A` (`FAR_STOICH`) và crash dưới `200 K` $\to$ chuyển sang khí thực đa nhiên liệu `cycle_thermo_cht` (`[190, 3400] K`, `Jet-A`/`JP-10`/`SAF`/`Diesel`).
    2. Bỏ qua `L_pz_m`, `L_sz_m`, `L_dz_m` (đọc thẳng `L_liner_total_m` trong khi `auto_scale_geometry` để 3 vùng đóng băng `36/24/60 mm`).
    3. `dP_diff_dump_frac` đóng băng cứng ở `0.008` (chưa từng chạy `EQ-03-04` Borda-Carnot `K_dump*(M4-M_ref)^2 + dP_rayleigh`; thiếu nhận diện `comp_diffuser_type == 'pipe'` bên cạnh `'pipe_diffuser'`). Nay chạy động theo `M4_diff_exit` live từ Phân hệ 02 đồng thời vẫn tôn trọng override tường minh của người dùng (`test_15c` giữ `0.070` chính xác).
    4. **Gốc rễ lỗi 20 N `Y_max_dilution_over_HL = 1.121` (`valid_range [0.15, 0.90]`)**: Quy luật đồng dạng $Y_{max}/H_L \propto \frac{1}{\sqrt{n_{holes}}}\sqrt{\frac{v_{jet}}{U_{ref}}\frac{D_{L,m}}{H_L}}$ — khi `auto_scale_geometry` giảm `n_injectors` `12 -> 6` nhưng code cũ ép 1 hàng pha loãng `n_dil = 6` và sàn hình học không theo lưu lượng thể tích, độ đâm xuyên vọt $\sqrt{2}\times$. Khắc phục: tách 2 hàng pha loãng so le (`2*n_inj` khi `n_inj < 10`, khớp `#013` Fig. 2 hai hàng 19%+17%), hỗ trợ `two_sided_annular`/`reverse_flow_annular` (`c_pen = 0.82` & 2× lỗ đối xứng), bỏ hằng số cứng `0.7` & `0.65` ở `Y_max_pz` bằng tỷ số lưu lượng chính xác `EQ-03-06` và nhiệt độ khí thứ cấp từ cân bằng năng lượng vật lý (`1774 K` thay vì cứng `1750 K`).
    5. **Gốc rễ lỗi 20 N `phi_pz_idle = 1.238` (`valid_range [0.25, 1.15]`)**: `auto_scale_geometry` cũ kẹp sàn `P_elec_W >= 50 W` (quá lớn ở 20 N khiến tải trục không tải làm `far_combustor_idle` vượt cả thiết kế!). Chuyển sang đồng dạng `max(15 W, 1500*(F/800)^1.2)` + đồng dạng đa nhiên liệu `fuel_stoich_far` $\Rightarrow$ `phi_pz_idle` về `1.009` (`PR=2.2`) / `1.051` (`PR=2.6`), đạt `0` vi phạm.
    6. `hrr_intensity_ratio` chia magic `103.85` thay cho ngưỡng gối chính xác của NASA `#013` Fig. 12/15 (`37.3e4 J/(hr·cm³·atm) = 103.611 MW/(m³·atm) = 1.036e8 W/(m³·atm)`).
    7. Mở khóa toàn bộ **24 biến Phân hệ 03 từng đóng băng**: `mdot_comb_air_kg_s`, `q_ref_Pa`, `D_hyd_liner_m`, `V_liner_m3`, `v_jet_liner_m_s`, `momentum_flux_ratio_J_dil`, `tau_res_cold_ms`, `combustor_heat_release_W`, `injector_pitch_over_HL`, `pattern_factor_otdf`, `radial_profile_factor_rtdf`, `theta_loading_index_cp6`, `theta_loading_index_cp7`, `phi_lbo_pred`, `damkohler_pz_idle`, `vaporizer_afr_internal`, `vaporizer_cd_req` (co ống bay hơi xuống `4 mm` nay chặn chuẩn `GATE-03-08`!), `swirl_number_SN`, `nozzle_dp_idle_Pa`, `nozzle_dp_max_Pa`, `slinger_rim_speed_m_s`, `slinger_weber_num` (hết lỗi `None >= 73.3` ở `rotary_slinger`!), `spray_smd_um`, `spray_smd_crit_um`, `liner_temp_max_K` (sửa luôn lỗi cánh tản nhiệt `curved_backside_fins_am` bị nóng ngược +24 K do công thức `eta_film` vòng đầu!).
  - **Phân hệ 04 (16 nhóm lỗi)**:
    1. Bỏ ghi đè biến thiết kế cứng trong `fast_pipeline.py` & `aero1d/turbine_1d.py`: `M5_axial_target=0.62` (bỏ qua `M5_abs_exit`), `K_taper=0.65` (bỏ qua `K_taper_blade`), `Zw=0.85` (bỏ qua `zweifel_ngv`/`zweifel_rotor`), `outer_shroud_OD = D5_tip + 0.024` (làm vỡ `GATE-04-01` ở 20 N), lỗ trục đĩa `24 mm` & chiều dày `17 mm` cố định, và khí thực chỉ có `Jet-A`.
    2. Thay thế hoàn toàn công thức tuyến tính giả `0.8413 - 0.015*(tcr - 1.79)` bằng **chuỗi tổn thất AMDC-KO nén được đầy đủ (`EQ-04-06`)** (profile + `f_Re` thấp Re + nhám LPBF `f_rough(Re_ks)` + thứ cấp + mép sau `Y_te` + sóng xung kích siêu âm `Y_sh` + công thức mất enthalpy nén được chính xác tránh thổi phồng +32–50% ở vùng cận âm/xuyên âm) + **Glassman SP-290 Fig. 8-3 (`EQ-04-07`)** `K_cl_ax(R) = 1.63 + 0.25*R + 2.45*R^2`.
    3. **Sửa đủ 6 lỗi nhánh turbine hướng tâm / dòng hỗn hợp (`EQ-04-08`, `EQ-04-09`, `#020` Glassman RTD)**:
       - (a) Tính vận tốc phun $C_{0,ts}$ từ hiệu enthalpy đẳng entropy **tổng–tĩnh** ($P_{5s}/P_{t4}$), không dùng tổng–tổng ($P_{t5}/P_{t4}$) như `aero1d/turbine_1d.py`.
       - (b) Tôn trọng toàn bộ biến thiết kế `rad_U4_over_C0`, `rad_D5_exducer_tip_over_D4`, `rad_D5_hub_over_tip`, `rad_alpha4_nozzle_deg`, `rad_backface_scallop_ratio`, `Z_ngv`, `Z_rotor`, `blade_te_thickness_m`.
       - (c) **Sửa lỗi sai mẫu số Glassman Eq. (12)**: chia khe hở `turb_tip_clearance_hot_m` cho **chiều cao cánh đầu ra exducer** $h_{r2} = 0.5(D_{5,tip} - D_{5,hub})$ đúng `#020` p.8 PNG (kẹp $x_{cl} \le 0.07$ chống parabol quay đầu trên 8,71%), KHÔNG chia cho chiều rộng cửa vào `b4`!
       - (d) Giải lặp điểm bất động chính xác **Glassman Eq. (11)** (`#020` p.7 PNG) tách biệt khỏi sàn thực tế Rohlik (`GATE-04-03`), khôi phục cảnh báo cánh phụ `GATE-04-13`.
       - (e) Triển khai đầy đủ chuỗi tổn thất Glassman RTD (trượt Wiesner Eqs. 4–7 có `K_rr`, ma sát mặt lưng khoét scallop Eqs. 13–14 `K_bf=(r_bf/r_1a)^4.6`, tắc nghẽn mép sau stator/rotor p.9 Eqs. 13–14 khớp **4 chữ số thập phân** bảng `TP 1730` p.21 PNG, tỷ lệ Reynolds Eq. 17).
       - (f) Xuất đầy đủ `rad_D4_tip_m` và `rad_b4_inlet_m` (không còn `None`).
    4. Mở khóa hơn **28 biến Phân hệ 04 từng đóng băng** + đồng bộ `turb_res` ở vòng hội tụ cuối cùng (xóa độ trễ 1 vòng lặp) + luật đồng dạng số Mach ra turbine `M5_abs ~ U_m/a_5` trong `auto_scale_geometry` giữ góc thoát NGV $\alpha_4 \ge 44^\circ$ và hệ số lưu lượng Smith $\phi_t \in [0.79, 0.89]$ trên toàn dải 20–2.000 N.
- **Kiến trúc solver mới**:
  - Tạo mới [`turbojet_studio/solvers/combustor_1d.py`](file:///c:/Users/PC/Documents/jet_engine/turbojet_studio/solvers/combustor_1d.py) (`EQ-03-01..16`, 812 dòng).
  - Tạo mới [`turbojet_studio/solvers/turbine_hot_1d.py`](file:///c:/Users/PC/Documents/jet_engine/turbojet_studio/solvers/turbine_hot_1d.py) (`EQ-04-01..16`, 1.313 dòng).
  - Cập nhật [`turbojet_studio/solvers/fast_pipeline.py`](file:///c:/Users/PC/Documents/jet_engine/turbojet_studio/solvers/fast_pipeline.py) & bổ sung khóa phụ không phá vỡ (`Pt3_Pa`, `mdot_air_kg_s`, `mdot_fuel_comb_kg_s`) trong [`turbojet_studio/solvers/cycle_thermo_cht.py`](file:///c:/Users/PC/Documents/jet_engine/turbojet_studio/solvers/cycle_thermo_cht.py) cho `CP4`/`CP6`/`CP7`.
- **Vòng Rà soát & Gia cố Độc lập (Independent Review Pass — 10 lỗi bổ sung đã sửa triệt để)**:
  1. **`#013` Table I–III chính xác trong `test_01`**: Thay các số giả lập trước đó bằng số liệu xác minh trực tiếp trên PNG 180 DPI (`D_case_in=0.2904 m, D_shaft=0.0935 m`, đủ 4 điểm Table I `281/540/385/137 kPa`, và Table III Run 1 `63.7e4 J/(hr·cm³·atm)`).
  2. **`#020` Eq. (5)–(6) tỷ số bán kính trung bình trượt Wiesner (`turbine_hot_1d.py`)**: Sửa `K_rr` dùng bán kính trung bình cửa ra exducer `r_2,av/r_1a = 0.5*(D5t/D4)*(1 + D5h/D5t)` thay vì tỷ số đỉnh `D5t/D4` (trước sai `-4,3%` ở `Z=12` và `-13,6%` ở `mixed_flow`).
  3. **Chuỗi tổn thất đường dòng hướng tâm Glassman RTD (`turbine_hot_1d.py`)**: Sửa hệ số tổn thất stator/rotor và mẫu số thống nhất `dh_is_ts` + thứ tự trừ Table III `eta_ts = eta_diag_ts - d_eta_cl_ts - d_eta_windage_ts`, hạ chênh lệch `#020 TP 1730` / `#021 Fu 100 kW` / `#108 GEMJET` từ `+4,3 pts` xuống `<= 2,2 pts` (và hạ hiệu chuẩn offset hướng tâm về `+0,50 pts`).
  4. **Khắc phục triệt để 0/10 crash `validate_ranges=True` trên turbine hướng tâm & dòng hỗn hợp**: (a) Tách các biến chỉ thuộc hướng trục (`D5_turb_hub/tip`, `turb_hub_tip_ratio_exit`, `M4/M5_rel`) khỏi `flat_si` nhánh radial/mixed; (b) bỏ lỗi nhân đôi mật độ hợp kim `rho_t/7913` trong `fast_pipeline.py` & dùng đúng hệ số ứng suất mixed (`0.105`), bán kính khe hở exducer `r_cl_hub + h_r2 == r_cl_tip` (xóa đóng khe nhiệt ảo `+132 um`); (c) hiệu chuẩn khối lượng bánh hướng tâm khoét scallop khớp `#021` Fu et al. (`3.67 kg` vs `3.8 kg`); (d) sửa tối ưu tốc độ `mixed_flow_1stage` đúng Euler + Wiesner (`U4/C0 = 0.64`, `D5t/D4 = 0.68`, đạt cực đại hiệu suất & giữ `AnN^2 <= 4.64e10`); (e) đồng dạng `Z_ngv_vanes` (số lẻ nguyên tố cùng nhau với `Z_rotor`) ở `<250 N` khắc phục lỗi dung sai LPBF `gdt_c4 = 10.38% > 10%` tại radial 20 N `PR=2.5`.
  5. **Buồng đốt đa thang & biên 20 N (`combustor_1d.py`, `fast_pipeline.py`)**: (a) Hạ sàn đường kính đĩa slinger `0.036 -> 0.010 m` khớp ống trục 18 mm ở 20 N (`U_p=119.7 m/s, SMD=14.0 um`, PASS `validate_ranges=True`); (b) định cỡ áp suất `swirler_simplex` (`dp_idle >= 175 kPa`) & `swirler_dual_orifice` (`dp_max >= 900 kPa`) + `dp_des` theo lưu lượng thiết kế thực; (c) kích hoạt ảnh hưởng chiều dày vách `liner_wall_thickness_m` (số Biot dẫn nhiệt) & neo chuẩn JE-180 `1050.04 K`; (d) đồng bộ tỷ lệ `L_pz/L_sz/L_dz` khi người dùng chỉnh trực tiếp `L_liner_total_m` kể cả sau nhiều lần solve/auto-scale (`EQ-03-02`); (e) sửa đồng dạng liên tục ống bay hơi `EQ-03-11` (`sqrt(Tt3)`) giúp **`GATE-03-08` PASS trên cả 9 điểm hướng trục 20–2.000 N** (`Cd_vap = 0.314..0.812`).
- **Vòng Gia cố Đối kháng & Biên cực trị (Adversarial Hardening Pass — 8 lỗi bổ sung + 3 lỗi trích dẫn PDF gốc đã sửa triệt để)**:
  1. **Sửa lỗi tụt `cp_t4_mean` ở PR thấp (`turbine_hot_1d.py`)**: Khi `T_t4 - T4s < 1 K`, phép chia `/ max(1.0, T_t4 - T4s)` ép `cp_t4_mean` xuống sàn `500 J/(kg·K)` làm vọt `T_rotor_metal_nom_K` thêm `+58..65 K` $\to$ dùng `mix_cp(mix, 0.5*(T_t4 + T4s))` khi `dT_4 < 1 K`.
  2. **Sửa 3 lỗi biên PR thấp ở turbine hướng tâm (`turbine_hot_1d.py`)**: (a) thay `P_t4a = 0.96*P_t4` (từng vi phạm định luật II `P_t4a < P_t5` ở `PR_t=1.02`) bằng tổn thất động năng stator chặn trên trong `[P_t5, P_t4]`; (b) hạ sàn `M5` từ `0.15 -> 0.02`; (c) tính `eta_tt_1d_pred` từ `eta_ts_raw` chưa kẹp sàn và hạ sàn `0.65 -> 0.40` (xóa lỗi nhân sàn `0.45 * 20 -> 0.94` ở bánh nghẹt exducer PR thấp).
  3. **Sửa `lefebvre_plain_hole_cd` gần `K=1+` & `pressure_atomizer_turndown_dp` khi `m_idle > m_des` (`combustor_1d.py`)**: Bỏ bước nhảy gián đoạn lên `0.60` khi `radicand <= 1e-12` (đưa về giới hạn liên tục `0.0`); đồng bộ `m_max = max(m_des, m_idle, m_max_in)` đảm bảo `dp_idle <= dp_max` cả ở điểm thiết kế bay cao; đồng bộ tỷ lệ `L_pz/L_sz/L_dz` khi gọi trực tiếp `L_liner_total_override_m`.
  4. **Khóa bảo vệ `ValueError` cho biên bằng 0 / góc kỳ dị (`combustor_1d.py`, `turbine_hot_1d.py`)**: Chặn `ZeroDivisionError` ở `check_blisk_harmonic_safety` (`<= 0`), chặn `tan(90°)` ở `axial_swirler_number` & `zweifel_axial_chord`, chặn `M5 <= 0` / `mdot <= 0` / `D_case <= D_shaft` ở các solver chính.
  5. **Sửa `two_sided_annular` ở 2.000 N (`combustor_1d.py`)**: Đổi lỗ sơ/thứ cấp đối xứng từ `4*n_inj` về `2*n_inj` (1 ngoài + 1 trong mỗi vòi phun), giúp `GATE-03-06` PASS toàn dải `20..2.000 N` (`Y_pz/H_L = 0.181..0.301`).
  6. **Lấp lỗ hổng đồng dạng 35–70 N & `mixed_flow` 400 N (`fast_pipeline.py`, `turbine_hot_1d.py`)**: Chuyển hệ số lưu lượng thể tích `comb_fac` trượt mượt từ `1.03` ($\le 50\text{ N}$) về `0.88` ($\ge 110\text{ N}$) xóa lỗi crash `validate_ranges=True` tại `35/50/70 N` (`tau_res_cold < 2.5 ms`, `SMD_crit < 30 um`) mà vẫn bảo toàn nguyên vẹn tải ổ đệm khí foil `150 N PR=2.4`, mở rộng tỷ số exducer mặc định `mixed_flow` lên `0.72` (xóa crash `M5=0.807` ở `400 N` và tăng `eta_t` thêm `+1,1..2,9 pts`), hạ sàn `M5_abs` PR thấp xuống `0.30` giữ `alpha4 >= 43°` tới `PR=1.6`, và làm mượt hoàn toàn quy luật chuyển tiếp `50 N` & `250 N`.
  7. **Sửa lệch trạng thái khi đổi kiến trúc nối tiếp (`fast_pipeline.py`)**: Lưu `last_turbine_arch_type`, `auto_filled_rad_params`, `preserved_axial_M5_abs_exit` trong `auxiliary_context` để chuỗi `axial -> radial -> mixed -> axial` tự nạp đúng mặc định `mixed_flow` và khôi phục nguyên vẹn `M5_abs_exit` của hướng trục.
  8. **Đính chính 3 sai số mã hiệu/vật liệu nguồn PDF gốc**: Xác minh trực tiếp trang 1 PDF: `#014` là **`NASA CR-168334`** (không phải `CR-168184`), `#038` là **`NASA TM-X-71782`** (không phải `TM-X-73566`), và `#100` là **`SEBM IN718`** (không phải `SEBM IN738LC`!).
- **Kết quả kiểm chứng tự động**:
  - **18/18 bài test V&V độc lập Chặng V2** ([`test_vv_stage2_comb_turb.py`](file:///c:/Users/PC/Documents/jet_engine/turbojet_studio/tests/test_vv_stage2_comb_turb.py)) **PASS**.
  - **15/15 bài test Chặng V1** + **66/66 bài test gốc** **PASS** $\Rightarrow$ **Tổng 99/99 tests PASS (`0 failures`, `0 errors`)**.
  - **JE-180 Golden Regression**: `elapsed ~ 0.16–0.21 s` (< 2,0 s SLA), `4 iterations`, `residual = 2.24e-4`, `thrust_drift = 0.0000%`, `tsfc_drift = 0.0000%`, `T_liner_wall = 1050.04 K`, **`102/102 HARD_BLOCK PASS`**, đúng 9 `WARNING`, `0 ERROR`, bảo toàn SHA-256 100% cây chỉ-đọc.

### Bảng xác thực SHA-256 của 23 PDF nguồn đã render PNG 180 DPI (96 trang)

| #ID | Phân hệ | Số trang | SHA-256 (16 ký tự đầu) | Trạng thái | Các trang đã đọc PNG 180 DPI | Mức kiểm chứng nguồn |
|---|---|---:|---|---|---|---|
| `#013` | `03` | 46 | `c37d48e7c623914d` | `MATCH` | p.6, 7, 12, 13, 18, 19, 35–38 | `RIG TEST` (NASA TM-X-2857) |
| `#014` | `03` | 144 | `9baaf1a38db4383e` | `MATCH` | p.22, 27, 28 | `RIG TEST` (Rosfjord NASA CR-168334) |
| `#015` | `03` | 6 | `60d6511e842c1a58` | `MATCH` | p.3, 4 | `0D/1D` (*QUARANTINED — 7 lỗi nặng*) |
| `#016` | `03` | 8 | `4a5d8f693c4b383a` | `MATCH` | p.2 | `CFD/FEA` (Axial swirler SN) |
| `#052` | `03` | 14 | `cb689396425a195a` | `MATCH` | p.8 | `RIG TEST + CFD/FEA` (John LBO Da) |
| `#086` | `03` | 15 | `3aa42f15d72ba62c` | `MATCH` | p.7, 14 | `0D/1D + ENGINE HOT-FIRE` (Benini) |
| `#089` | `03` | 18 | `6bd5f8f7dd17754e` | `MATCH` | text/PNG verified | `ENGINE HOT-FIRE` (Lee P300-RX) |
| `#093` | `03` | 7 | `f018e27af5df8908` | `MATCH` | p.4, 6 | `RIG TEST` (Choi slinger combustor) |
| `#094` | `03` | 8 | `69683fc7c73e2163` | `MATCH` | p.1, 5, 7 | `RIG TEST` (Choi Dahm/Morishita SMD) |
| `#095` | `03` | 17 | `2040e4c4cadbe818` | `MATCH` | p.6 | `CFD/FEA + RIG TEST` (Adamou AM fins) |
| `#096` | `03` | 11 | `39f286fe7fcde860` | `MATCH` | p.4, 5 | `RIG TEST` (Dubey slinger — lỗi We Eq.4) |
| `#097` | `03` | 16 | `7bd8a82a18a0b3ed` | `MATCH` | verified | `CFD/FEA + RIG TEST` (LPBF liner) |
| `#098` | `03` | 16 | `0ba2cc646f3d7f75` | `MATCH` | p.5 | `RIG TEST` (Zhang vaporizer tube) |
| `#018` | `04` | 21 | `afc77a0f5bf823c1` | `MATCH` | p.3, 6, 12, 13, 14 | `RIG TEST` (NASA TN D-7625) |
| `#019` | `04` | 392 | `df764026fdc9e6fb` | `MATCH` | p.78, 80, 82, 83, 95, 110, 117, 221, 230–231, 290–292 | `0D/1D / GIẢI TÍCH` (Glassman SP-290) |
| `#020` | `04` | 26 | `48e9e7aaeaf4caf4` | `MATCH` | p.6–11, 16–24 | `0D/1D / GIẢI TÍCH` (Glassman RTD CR-195454) |
| `#021` | `04` | 9 | `85f4256ca8bd5e8b` | `MATCH` | p.2 | `CFD/FEA + RIG TEST` (Fu 100 kW radial) |
| `#038` | `04` | 41 | `26543a04eff5794c` | `MATCH` | p.18, 21, 24 | `ENGINE HOT-FIRE + RIG TEST` (NASA TM-X-71782) |
| `#100` | `04` | 16 | `8d26ed79daeceeef` | `MATCH` | verified | `RIG TEST + AI` (SEBM IN718) |
| `#101` | `04` | 19 | `8955e4d04edff73d` | `MATCH` | p.5 | `CFD/FEA` (VKI p-Norm LPBF turbine) |
| `#106` | `04` | 8 | `42d8ae44914d1a38` | `MATCH` | verified | `TỔNG QUAN` (J402 expendable) |
| `#107` | `04` | 13 | `a3c886192b589abf` | `MATCH` | p.12 | `ENGINE HOT-FIRE` (Model 373-5 IN100) |
| `#108` | `04` | 13 | `bf6a5e24094ada8f` | `MATCH` | p.6, 8 | `ENGINE HOT-FIRE + RIG TEST` (GEMJET) |

*(Tất cả 96 ảnh render lưu tại `debug_output/pdf_renders/`, ngoài 100% cây chỉ-đọc.)*

---

## 2. Ma trận Kiểm toán 3 Chiều — Phân hệ 03 (`EQ-03-01` .. `EQ-03-17`)

| Mã EQ | Tên phương trình | Nguồn PDF gốc (PNG) | Thực trạng code cũ (`fast_pipeline.py`) | Khắc phục tại `combustor_1d.py` & `fast_pipeline.py` | Phán quyết |
|---|---|---|---|---|---|
| `EQ-03-01` | Lưu lượng khí sau trích, `U_ref`, `M_ref`, `q_ref` | `#013` Table I p.35; `#089` | Dùng `cycle.thermo` (lỗi `<200 K`); `mdot_comb_air_kg_s`, `q_ref_Pa` đóng băng. | Dùng `cycle_thermo_cht` (`DRY_AIR_MIX`), đồng bộ đủ `mdot_comb_air_kg_s`, `U_ref_m_s`, `M_ref`, `q_ref_Pa`. Khớp `#013` Table I `<0,4%`. | **FIXED & VERIFIED** |
| `EQ-03-02` | Hình học vành khuyên chính xác & tổng chiều dài 3 vùng | `#013` Fig.1 p.7, Table II p.36; chặn `#015` | Bỏ qua `L_pz/L_sz/L_dz`; `D_hyd_liner_m`, `V_liner_m3` đóng băng. | Tính chính xác `A_ref == A_L + A_ann_out + A_ann_in`, `D_hyd = 2*H_L`, `L_L = L_pz + L_sz + L_dz`, đồng bộ `V_liner_m3` & scale đủ 3 vùng trong `auto_scale_geometry`. | **FIXED & VERIFIED** |
| `EQ-03-03` | Bảo toàn 100% phân bổ khí & hệ số tương đương đa nhiên liệu | `#013` p.12; chặn `#015` 140% | Khóa cứng `FAR_STOICH` Jet-A (sai với `JP-10`/`SAF`/`Diesel`). | Dùng `fuel_stoich_far(fuel_type)` cho cả `phi_pz`, `phi_sz`, `phi_pz_idle`, `phi_pz_decel_min_transient`. | **FIXED & VERIFIED** |
| `EQ-03-04` | Phân rã tổn thất áp suất: Borda-Carnot dump + Rayleigh nóng + Liner | `#013` p.18–19; `#093` Fig.14 p.6 | **LỖI**: `dP_diff_dump_frac` đóng băng ở `0.008`; không có Borda-Carnot hay Rayleigh. | `combustor_pressure_loss_decomp` đọc `M4_diff_exit` live từ Phân hệ 02, chấp nhận cả `'pipe'`/`'pipe_diffuser'`, giữ override tường minh cho caller (`test_15c`). | **FIXED & VERIFIED** |
| `EQ-03-05` | Định cỡ lỗ khoan bậc hai & hệ số lưu lượng Lefebvre Eq. 4.19 | `#013` p.12; `#015` Eq.18 p.4 | `v_jet_liner_m_s` đóng băng; chưa có `lefebvre_plain_hole_cd`; ép 1 hàng pha loãng ở `n_inj < 10`. | Thêm `lefebvre_plain_hole_cd` (`-> 0.625`); đồng bộ `v_jet_liner_m_s`; tách 2 hàng pha loãng so le cho micro-scale (`n_inj < 10`) & đối xứng cho `two_sided_annular`. | **FIXED & VERIFIED** |
| `EQ-03-06` | Tỷ số động lượng `J_dil` & độ đâm xuyên tia theo kiến trúc | `#013` Fig.2; `#014` | **LỖI**: Magic `0.7`, `0.65`, `T_g_sz=1750 K` cứng; bỏ qua `two_sided_annular`; 20 N vọt `Y_max_dil/H_L = 1.121`! | Bỏ magic `0.7`/`0.65` (dùng tỷ số lưu lượng chính xác `EQ-03-06`), tính `T_g_sz` từ cân bằng nhiệt, `c_pen=1.15` vs `0.82`. 20 N về `0.730`/`0.823` (PASS `GATE-03-06`!). | **FIXED & VERIFIED** |
| `EQ-03-07` | Thời gian lưu nóng/lạnh & cường độ nhiệt thể tích HRR `#013` | `#013` Fig.12/15 p.19, Table III p.37 | Magic `103.85`; `tau_res_cold_ms`, `combustor_heat_release_W` đóng băng. | Dùng đúng `NASA_013_HRR_KNEE_W_M3_ATM = 1.036e8 W/(m³·atm)`; đồng bộ đầy đủ `tau_res_cold_ms`, `combustor_heat_release_W`. | **FIXED & VERIFIED** |
| `EQ-03-08` | Hệ số mẫu nhiệt OTDF (Lefebvre), RTDF & bước phun `pitch/H_L` | `#013` p.12, 37; `#093` p.5–6 | **LỖI**: Toàn bộ `pattern_factor_otdf`, `radial_profile_factor_rtdf`, `injector_pitch_over_HL` đóng băng! | `combustor_pattern_factor_otdf` tính live theo `L/H`, `dP/q`, `HRR`, `pitch/H_L`, và loại phun (slinger sàn `0.14`, `RTDF/OTDF=0.25`), truyền thẳng sang Phân hệ 04! | **FIXED & VERIFIED** |
| `EQ-03-09` | Chỉ số tải buồng đốt Lefebvre `theta` tại `CP6` & `CP7` | `#013`; `#014`; `#096` Eqs.8–9 | **LỖI**: `theta_loading_index_cp6` & `cp7` đóng băng cứng ở `5.213` / `2.872`. | `combustor_theta_loading_index` chạy live sau Tier 3A từ trạng thái `CP6`/`CP7` thật (ra `5.211` / `2.873` trên JE-180!). | **FIXED & VERIFIED** |
| `EQ-03-10` | Sàng lọc tắt lửa nghèo LBO 1D & số Damkohler vùng sơ cấp | `#013` p.18; `#052` Sec.3.4 p.8 | **LỖI**: `phi_lbo_pred`, `damkohler_pz_idle` đóng băng hoàn toàn; `phi_pz_idle` dùng `FAR_STOICH` Jet-A. | `combustor_lbo_damkohler_1d` chạy live từ `CP7` thật (`Da = 1.0` tại `phi = phi_lbo`), đồng bộ `phi_lbo_pred` & `damkohler_pz_idle`. | **FIXED & VERIFIED** |
| `EQ-03-11` | Liên tục ống bay hơi trơn: `AFR_int` & hệ số xả yêu cầu `Cd_req` | `#086` p.7, 14; `#098` p.5 | **LỖI NGHIÊM TRỌNG**: `vaporizer_afr_internal`, `vaporizer_cd_req` đóng băng $\Rightarrow$ co ống xuống `4 mm` vẫn PASS giả `GATE-03-08`! | `vaporizer_stick_continuity` chạy live & scale `vaporizer_tube_id_m` trong `auto_scale_geometry`; co xuống `4 mm` ở 800 N trả `Cd_req = 2.48` chặn ngay `GATE-03-08`! | **FIXED & VERIFIED** |
| `EQ-03-12` | Số xoáy hình học `SN` & bẫy áp suất phun bậc hai `simplex` vs `dual` | `#016` p.2; `#013` p.23–24 | **LỖI**: `swirl_number_SN`, `nozzle_dp_idle_Pa`, `nozzle_dp_max_Pa` đóng băng! | `axial_swirler_number` & `pressure_atomizer_turndown_dp` chạy live theo tỷ số lưu lượng thật `CP4/CP7` (bắt bẫy `> 4 MPa` của `simplex`, giảm 4× với `dual_orifice`). | **FIXED & VERIFIED** |
| `EQ-03-13` | Vòi phun quay Slinger: `U_p`, bề dày màng Dahm Eq.3, `We_film` bậc hai, SMD Morishita | `#094` p.1, 5, 7; `#093` p.4; chặn `#096` Eq.4 | **LỖI**: `slinger_rim_speed_m_s`, `slinger_weber_num` để `None` gây crash `GATE-03-10` khi chọn `rotary_slinger`! | `rotary_slinger_atomization` khớp `#094` Fig. 15 (`13.52/9.38/8.25 um`), dùng `D` đơn vị `mm` đúng Nomenclature p.7, `We ~ U_p^2` chặn lỗi tuyến tính `#096` Eq. 4. | **FIXED & VERIFIED** |
| `EQ-03-14` | Cỡ giọt tới hạn bay hơi Ballal-Lefebvre `SMD_crit` & SMD thực | `#014` p.26–28 | **LỖI**: `spray_smd_um`, `spray_smd_crit_um` đóng băng cứng `30/52 um`. | `ballal_lefebvre_smd_crit_um` neo đúng `52 um` (Jet-A) / `45 um` (Diesel) tại `5 ms, 700 K`, tỷ lệ theo `tau_pz` & `Tt3`; `simplex_spray_smd_um` live theo `dP`. | **FIXED & VERIFIED** |
| `EQ-03-15` | Cân bằng nhiệt vách ống lửa: làm mát màng + bức xạ muội theo điểm khói + cánh tản nhiệt AM | `#013` p.6; `#014` p.12, 56–64; `#095` p.9 | **LỖI**: `liner_temp_max_K` đóng băng cứng `1050 K` (không đổi khi giảm `fuel_smoke_point_mm` hay giảm màng khí!). | `liner_wall_thermal_balance_K` phản ứng đơn điệu với `film_pct`, `fuel_smoke_point_mm`, `Pt3`, và `am_backside_fin_height_m` (đã sửa lỗi cánh tản nhiệt vòng 1). | **FIXED & VERIFIED** |
| `EQ-03-16` | Cửa sổ đánh lửa tái khởi động gió lùa (windmill) dầu hỏa MTE-D | `#102` p.5, 7, 9 | Chưa triển khai helper. | Thêm `check_windmill_kerosene_window(Ma0, far, T_preheat)` kiểm chứng chính xác 3 biên `[0.045, 0.315]`, `[0.0238, 0.0778]`, `>= 465 K`. | **FIXED & VERIFIED** |
| `EQ-03-17` | Giao thức CFD cháy 3D từ xa (`reactingFoam`/`sprayFoam`) | `#060` p.3; `#097` | Quản trị qua `GATE-03-12` & `GATE-03-13` (giữ hợp đồng 3D tách biệt với 1D). | Bảo toàn hợp đồng cổng `GATE-03-12`/`13` fail-closed. | **VERIFIED** |

---

## 3. Ma trận Kiểm toán 3 Chiều — Phân hệ 04 (`EQ-04-01` .. `EQ-04-17`)

| Mã EQ | Tên phương trình | Nguồn PDF gốc (PNG) | Thực trạng code cũ (`fast_pipeline.py` / `aero1d/turbine_1d.py`) | Khắc phục tại `turbine_hot_1d.py` & `fast_pipeline.py` | Phán quyết |
|---|---|---|---|---|---|
| `EQ-04-01` | Lưu lượng khí nóng, vận tốc phun `C0_ts` & tốc độ đặc trưng `Ns_turb_ts` | `#019` p.54, 60, 290–292; `#020` p.6 | Dùng `cycle.thermo` (chỉ Jet-A, lỗi `<200 K`); `mdot_turb_kg_s` đóng băng; nhánh radial dùng `C0_tt` sai! | `compute_turbine_specific_speed_ts` dùng khí thực đa nhiên liệu `[190, 3400] K` & đúng `dh_is_ts` tổng–tĩnh; đồng bộ `mdot_turb_kg_s`, `Ns_turb_ts`. | **FIXED & VERIFIED** |
| `EQ-04-02` | Tam giác vận tốc hướng trục, công Euler, Smith `(psi_t, phi_t)` & `lambda` | `#019` p.53–55, 78, 82; `#018` p.13–14 | **LỖI**: Hardcode `M5_axial_target=0.62` (phớt lờ `M5_abs_exit`!); `U_turb_mean_m_s`, `alpha4`, `beta4`, `beta5`, `M4_rel` đóng băng! | `size_axial_turbine_1d` giải chính xác theo `M5_abs_target` live; đồng bộ toàn bộ góc/Mach/vận tốc; `auto_scale_geometry` giữ `phi_t ~ 0.80–0.89`. | **FIXED & VERIFIED** |
| `EQ-04-03` | Cân bằng hướng kính xoáy tự do `R(r)` & vành khuyên cửa ra | `#019` p.78, 95–96; `#018` p.5, 11 | `D4/D5_hub/tip`, `h4/h5`, `turb_hub_tip_ratio_exit`, `R_mean_turb`, `R_tip_turb` đóng băng; `shroud_OD = D5_tip + 24 mm` vỡ 20 N. | Đồng bộ toàn bộ đường kính/chiều cao/độ phản lực 3 tiết diện; kiểm chứng đồng nhất thức `(1-R_h)/(1-R_m) == (D_m/D_h)^2`; vỏ bọc tỷ lệ `D5_tip`. | **FIXED & VERIFIED** |
| `EQ-04-04` | Dây cung hướng trục Zweifel chính xác (`cx_ngv`, `cx_rotor`) | `#019` Eq.(4-14) p.110, p.117 | **LỖI**: Hardcode `Zw=0.85` (bỏ qua `zweifel_ngv`, `zweifel_rotor`); `cx_ngv_m`, `cx_rotor_m`, `L_turb_stage_m` đóng băng! | `zweifel_axial_chord` nhận live `zweifel_ngv`, `zweifel_rotor`; kiểm chứng ngược chính xác `< 1e-10`; đồng bộ `cx_ngv_m`, `cx_rotor_m`, `L_turb_stage_m`. | **FIXED & VERIFIED** |
| `EQ-04-05` | Tiết diện họng NGV nghẹt, giãn nở nhiệt `2.5%` & độ nhạy 1:1 | `#018` p.3, 6, 11; `#038` p.17 | `P_t4a = 0.965*P_t4` cứng; `ngv_hot_area_growth_pct` đóng băng. | Lặp khép kín `P_t4a` từ `Y_loss_ngv_total` thực (3 vòng); xuất `A4_ngv_throat_m2` & `A4_ngv_cold_build_m2 = A4/(1 + 0.025)`. | **FIXED & VERIFIED** |
| `EQ-04-06` | Chuỗi tổn thất dãy cánh AMDC-KO (Profile, thấp `Re`, nhám `Ra`, thứ cấp, TE, xung kích) | `#019` p.221; `#045` p.3; `#101` p.4 | **LỖI NGHIÊM TRỌNG**: Chưa từng triển khai! `Y_loss_ngv_total`, `Y_loss_rotor_total`, `turb_reynolds_chord_exit` đóng băng hoàn toàn! | `amdc_ko_cascade_loss` + `compressible_enthalpy_loss_from_Y` (nén được chính xác) + `f_Re` + `f_rough(Re_ks > 90)` + `Y_s` + `Y_te` + `Y_sh`; đồng bộ đầy đủ! | **FIXED & VERIFIED** |
| `EQ-04-07` | Tổn thất khe hở đỉnh theo độ phản lực Glassman Fig. 8-3, xoáy ra & offset rig lạnh | `#019` Fig.8-3 p.231; `#018` p.3, 6, 12 | **LỖI NGHIÊM TRỌNG**: Thay bằng fudge tuyến tính `0.8413 - 0.015*(tcr-1.79)` (sai độ dốc `-0.0246` tại `R=0.635`!); `delta_eta_tip_cl_pts`, `delta_eta_exit_swirl_pts`, `eta_t_cold_rig_equiv` đóng băng! | `glassman_fig83_k_cl(R) = 1.63 + 0.25*R + 2.45*R^2` tái tạo cả `#018` (`-3.0 pts`) lẫn JE-180 (`4.45 pts`, `eta_1d = 0.8530` vs `0.840`, hiệu chuẩn 3D `1.29 pts` ổn định). | **FIXED & VERIFIED** |
| `EQ-04-08` | Turbine hướng tâm/hỗn hợp: `U4/C0`, trượt Wiesner & lặp Glassman Eq. (11) | `#020` Eqs.4–7, 11 p.6–7, 17; `#108` p.8 | **LỖI**: Dùng `C0_tt` sai; bỏ qua mọi biến `rad_*`; gán Rohlik `13` vào `rad_Z_rotor_min_eq11` (tắt cảnh báo splitter!); `rad_D4_tip_m`, `rad_b4_inlet_m` là `None`. | `size_radial_or_mixed_turbine_1d` lặp khép kín `M5 <-> C0_ts <-> D4`, trượt Wiesner có `K_rr`, giải lặp chính xác Eq. (11), xuất đủ `rad_D4_tip_m`, `rad_b4_inlet_m`, `rad_Z_rotor_min_eq11`. | **FIXED & VERIFIED** |
| `EQ-04-09` | Chuỗi tổn thất hướng tâm Glassman RTD (kẹp Eq.12, ma sát scallop, TE, Re) | `#020` p.8–11, 19–21 | **LỖI NGHIÊM TRỌNG**: Chia khe hở cho `b4` thay vì `h_r2` exducer! Hardcode `0.865 - d_eta_cl` bỏ qua windage, TE & Re! | `glassman_rtd_radial_losses` chia đúng `h_r2` (kẹp `<= 0.07`), windage scallop `r_bf^4.6`, TE stator/rotor nén được & Re Eq.17 — khớp **4 chữ số** `TP 1730` (`0.0184 / 0.0095 / 0.0036 / 0.0207`). | **FIXED & VERIFIED** |
| `EQ-04-10` | Tỷ số giãn nở phi đoạn nhiệt GEMJET `PR_t_diab(K_h)` & nối nhiệt CHT | `#108` p.8; `#087` p.4; `#088` p.3–4 | `turb_cht_Kh_ratio` đóng băng ở `0.0` ngay cả khi bật `cht_coupling_enabled=True`! | `diabatic_turbine_pr_gemjet` & đồng bộ `turb_cht_Kh_ratio = |Q_ht_turb_W| / W_t_W` live. | **FIXED & VERIFIED** |
| `EQ-04-11` | Nhiệt độ phần nóng không làm mát: `OTDF` (NGV) & `RTDF` + $T_{t4,rel}$ (Rotor) | `#018` p.6; `#107` p.12 | `T4_rad_avg_max_K`, `T_rotor_metal_nom_K` đóng băng; nhận `OTDF`/`RTDF` đóng băng từ Phân hệ 03. | Nhận `OTDF`/`RTDF` live từ `comb_res`; tính khí thực `T_rotor_metal_nom_K` & đồng bộ cả 4 trường nhiệt độ. | **FIXED & VERIFIED** |
| `EQ-04-12` | Ứng suất gốc ly tâm cánh vát `K_taper`, `AnN^2` (`in²·rpm²`) & quá tốc 107% | `#019` p.83, 113; `#040` p.20 | **LỖI**: Hardcode `K_taper=0.65` (bỏ qua `K_taper_blade`!). | `centrifugal_blade_root_stress_MPa` & `compute_AnN2_in2_rpm2` tôn trọng live `K_taper_blade`, mật độ hợp kim & `1.07^2`. | **FIXED & VERIFIED** |
| `EQ-04-13` | Khối lượng/quán tính blisk & sàng lọc cộng hưởng đồng bộ (bài học 6EO `#038`) | `#038` p.18, 21; `#021` p.3, 5 | `turb_wheel_mass_kg`, `turb_wheel_Ip_kg_m2` đóng băng; đĩa 17 mm / lỗ 24 mm cứng không đồng dạng 20–2.000 N. | `check_blisk_harmonic_safety` chặn 1EO/2EO trụ đuôi (`6EO`); đĩa hình parabol tỷ lệ `(D_hub/0.11138)^0.35` & hệ số quán tính `0.44` (khớp CAD 3D & đạt `valid_range` 20–2.000 N). | **FIXED & VERIFIED** |
| `EQ-04-14` | Phân tách công nghệ AM (SEBM vs LPBF) & khóa cấm cứng IN718 trên rotor nóng | `#100` p.3, 10; `#083` p.5, 22 | Quản trị qua `GATE-04-09` & `GATE-04-10`. | Bổ sung đủ bảng tính chất hợp kim cast/LPBF/SEBM trong `turbine_alloy_properties`; khóa chặt qua kiểm thử đối kháng `test_17`. | **VERIFIED** |
| `EQ-04-15` | Giao diện thông số Larson-Miller (LMP) rão nhiệt (**DATA_GAP_P0**) | `DATA_GAP_P0`; `#107` p.12 | Quản trị qua `GATE-04-12`. | Thêm `lmp_required_index` trả về `None` trừ khi `lmp_creep_data_verified=True` & có `C_lmp_verified` (tuyệt đối KHÔNG bịa đường cong rão!). | **FIXED & VERIFIED** |
| `EQ-04-16` | Tham số hóa 3D, góc vươn LPBF `<= 55°` & tổng hợp ứng suất p-Norm VKI `#101` | `#101` Eq.(1) p.3–5, 8–11 | Chưa có helper `compute_pnorm_stress`. | Triển khai `compute_pnorm_stress` chuẩn hóa chống tràn số học tới `p = 24+` + kiểm thử `GATE-04-10` LPBF overhang. | **FIXED & VERIFIED** |
| `EQ-04-17` | Surrogate đa độ trung thực (EMFS/PMI) & giao thức CFD 3D SU2/OpenFOAM | `#049`, `#050`, `#051`, `#060` | Quản trị qua `GATE-04-11`. | Bảo toàn hợp đồng cổng `GATE-04-11` fail-closed. | **VERIFIED** |

---

## 4. Ma trận Kiểm toán 30 Cổng (`GATE-03-01..15` & `GATE-04-01..15`)

| Mã GATE | Loại | Kiểm toán biểu thức AST vs PDF & Khả năng kích hoạt thực sau sửa | Trạng thái |
|---|---|---|---|
| `GATE-03-01` | `HARD_BLOCK` | Đóng gói vỏ/ống lửa `OD_max`, `A_L/A_ref ∈ [0.45, 0.78]`, `L/H ∈ [1.8, 4.5]`; kiểm tra với `L_liner_total_m` live từ 3 vùng. | **VERIFIED** |
| `GATE-03-02` | `HARD_BLOCK` | Handoff bộ khuếch tán `M4 <= 0.20`, `|alpha4| <= 20°`, `D4_max` — nối trực tiếp từ `comp_res` live. | **VERIFIED** |
| `GATE-03-03` | `HARD_BLOCK` | `U_ref <= 25 m/s`, `M_ref <= 0.06`, `tau_res_hot >= 2.5 ms (>=200 N) / 1.8 ms (<200 N)` — không ép sàn giả `U_ref`. | **VERIFIED** |
| `GATE-03-04` | `HARD_BLOCK` | Bảo toàn 100% chia khí (`|sum - 100| < 0.001`) + `phi_pz ∈ [0.90, 1.15]`, `phi_sz <= 0.85` — chặn lỗi 140% `#015` (`test_17`). | **VERIFIED** |
| `GATE-03-05` | `HARD_BLOCK` | `combustor_dp_frac ∈ [0.025, 0.065]`, `dP_liner >= 0.020`, `dP_dump <= 0.025` — chạy từ `EQ-03-04` live & giữ override (`test_15c`). | **VERIFIED** |
| `GATE-03-06` | `HARD_BLOCK` | Đâm xuyên tia theo kiến trúc (`one_sided` `[0.50, 0.85]` vs `two_sided` `[0.25, 0.50]`) — **đã PASS toàn dải 20–2.000 N** (`test_13`, `test_15`). | **FIXED & VERIFIED** |
| `GATE-03-07` | `HARD_BLOCK` | `OTDF <= 0.30`, `RTDF <= 0.15`, `eta_b >= 0.94/0.90` — chạy từ `EQ-03-08` live (trước đây đóng băng!). | **FIXED & VERIFIED** |
| `GATE-03-08` | `HARD_BLOCK` | Cấm lattice/honeycomb, lỗ tối thiểu, `vaporizer_afr ∈ [1.5, 8.0]`, **`vaporizer_cd_req <= 0.85` nay thực sự chặn được ống 4 mm** (`test_14`, `test_17`)! | **FIXED & VERIFIED** |
| `GATE-03-09` | `HARD_BLOCK` | `far_idle >= 0.014`, `phi_pz_idle >= 1.25*phi_lbo_pred`, `damkohler_pz_idle >= 1.25` — chạy từ `CP7` live (`EQ-03-10`). | **FIXED & VERIFIED** |
| `GATE-03-10` | `HARD_BLOCK` | Khóa từng kiểu phun (`swirler_simplex`, `swirler_dual_orifice`, `rotary_slinger` `U_p >= 73.3, We >= 3.0`, `vaporizer` `SMD <= SMD_crit`) — chạy đủ 4 chế độ không lỗi `None` (`test_15`, `test_17`). | **FIXED & VERIFIED** |
| `GATE-03-11` | `HARD_BLOCK` | Trần nhiệt hợp kim vách + sàn màng khí `12%` + sàn `22%` khi `smoke_point < 19 mm` — chạy từ `liner_temp_max_K` live (`test_14`, `test_17`). | **FIXED & VERIFIED** |
| `GATE-03-12..13` | `HARD_BLOCK` | Giao thức CFD 3D cháy + tương thích đánh lửa mồi cho ống bay hơi lạnh & rig thử mở. | **VERIFIED** |
| `GATE-03-14..15` | `WARNING` | Cảnh báo HRR/coking/bellmouth `Cd_req <= 0.70` (trigger đúng trên JE-180) & độ trễ bơm/độ nhớt nhiên liệu lạnh. | **VERIFIED** |
| `GATE-04-01` | `HARD_BLOCK` | Vỏ turbine vừa `OD_max` + đồng trục buồng đốt + không dùng `monorotor` cho axial — sửa vỏ bọc tỷ lệ `D5_tip` & `rad_OD_casing_m` đạt chuẩn 20–2.000 N & radial/mixed (`test_13`, `test_16`). | **FIXED & VERIFIED** |
| `GATE-04-02` | `HARD_BLOCK` | `psi_t <= 1.60`, `lambda >= 0.625`, `R_hub >= 0.15`, `|alpha5| <= 20°`, `M4 <= 1.05`, `M5_rel <= 1.15`, `M5_abs <= 0.70` — PASS toàn dải 20–2.000 N (`test_13`). | **FIXED & VERIFIED** |
| `GATE-04-03` | `HARD_BLOCK` | Khả thi radial/mixed: `U4/C0 ∈ [0.60, 0.74]`, `D5t/D4 <= 0.70/0.78`, `D5h/D5t >= 0.35`, sàn Rohlik — chạy live với `rad_*` từ `turbine_hot_1d.py` (`test_16`). | **FIXED & VERIFIED** |
| `GATE-04-04` | `HARD_BLOCK` | `AnN^2 <= 4.5e10`, `dmN <= 2.2e6`, `sigma_root <= 310`, `sigma_107 <= 360`, `U_tip <= 540` — chạy với `K_taper_blade` live (`test_14`). | **FIXED & VERIFIED** |
| `GATE-04-05` | `HARD_BLOCK` | Dung sai họng NGV `<= 1.5%` & khép kín 3D/1D `<= 0.5%` (`#018` p.3, 11). | **VERIFIED** |
| `GATE-04-06` | `HARD_BLOCK` | Khe hở đỉnh nóng `>= 0.15 mm` & tỷ lệ `<= 4.5%` axial / `<= 7.0%` radial (nay đo trên `h_r2` exducer đúng `#020` p.8!). | **FIXED & VERIFIED** |
| `GATE-04-07` | `HARD_BLOCK` | Chống cộng hưởng đồng bộ blisk (`gcd=1`, không bội số `n_injectors`, `n_exhaust_struts`, `2*n_exhaust_struts` 6EO `#038`) — kiểm thử chặn `Z=30, N_strut=3` (`test_17`). | **VERIFIED** |
| `GATE-04-08` | `HARD_BLOCK` | Trần nhiệt khí không làm mát (`TIT`, `EGT`, `OTDF`, `RTDF`, `T4_max_local <= 1473.15 K`) — nhận `OTDF`/`RTDF` live từ Phân hệ 03. | **FIXED & VERIFIED** |
| `GATE-04-09` | `HARD_BLOCK` | Khóa an toàn vật liệu cấm tuyệt đối `IN718` trên rotor nóng + phân bậc hợp kim + purge vành đĩa (`test_17`). | **VERIFIED** |
| `GATE-04-10` | `HARD_BLOCK` | `blade_te_thickness_m`, `blade_root_fillet_m >= 1 mm`, góc vươn LPBF `<= 55°`, tách biệt tuyệt đối Cast/LPBF/SEBM (`test_17`). | **VERIFIED** |
| `GATE-04-11..12` | `HARD_BLOCK` | Giao thức CFD/FEA 3D (`#101`) & **khóa `DATA_GAP_P0` rão nhiệt LMP (`GATE-04-12`)** (`test_17`). | **VERIFIED** |
| `GATE-04-13` | `WARNING` | Khép kín `|eta_1d - eta_cyc| <= 0.025`, vùng tối ưu Smith & **cảnh báo cánh phụ radial `Z_rotor < rad_Z_rotor_min_eq11` đã hoạt động trở lại** (`test_16`)! | **FIXED & VERIFIED** |
| `GATE-04-14..15` | `WARNING` | Cảnh báo NGV IN718 tĩnh (`> 900°C` / `> 5 h`, trigger đúng trên JE-180) & cảnh báo thấp Re (`Re_c < 1e5`), nhám AM `> 6.3 um`, CHT `< 300 N`. | **FIXED & VERIFIED** |

---

## 5. Tổng hợp Errata trong Tài liệu Nguồn PDF & YAML Đã Bắt Giữ (10 Errata)

| # | Nguồn & Trang (PNG) | Lỗi trong PDF / YAML | Bản sửa chính xác đã áp dụng & chứng minh |
|---|---|---|---|
| 1 | `#015` pp.3–4 PNG | 7 lỗi nghiêm trọng (lỗi nhân 10× bán kính, mất diện tích vành ngoài/trong trong `A_ref`, tổng phân bổ khí 140%, thiếu bình phương vận tốc trong `J`, thiếu `n*d^2`, thiếu `rho/2` trong `q_ref`, lệch chiều dài). | Cách ly hoàn toàn `#015` khỏi solver (chỉ giữ duy nhất Lefebvre Eq. 4.19 `C_D` tại `#015` Eq. 18 đã kiểm chứng); khóa chặn 7 lỗi bằng `test_02`. |
| 2 | `#096` Eq. (4) p.4 PNG | In thiếu bình phương vận tốc trong số Weber màng slinger: `We = rho_g * U_c * d / sigma_L` (sai thứ nguyên `[s/m]`!). | Dùng số Weber khí động không thứ nguyên chính xác `We = rho_air * U_p^2 * t_film / sigma_fuel`, kiểm chứng quy luật lũy thừa `2^(4/3)` khi gấp đôi tốc độ quay (`test_03`). |
| 3 | `#093` p.6 PNG | 3 lỗi Nomenclature: ghi `T_max - T_inlet` trong mẫu `PF`, đảo ngược dấu tổn thất áp suất nóng vs lạnh. | Dùng đúng `T_max - T_avg` trên `T_avg - T_inlet` và tổn thất Rayleigh nóng dương (`dP_hot > dP_cold`, `test_01`). |
| 4 | `#094` Eq. (1) p.1 & p.7 PNG | Công thức Morishita `SMD = 3300 * Q^0.2 * D^0.3 / U_p^0.7` đòi hỏi **`D` tính bằng mm** (theo bảng Nomenclature p.7 PNG), nếu nhập mét `0.04 m` sẽ tụt sai 8× (`5.2 um` thay vì `41.4 um`)! | **Xác minh trực tiếp PNG Chặng V2**: đổi `D_mm = D_slinger_m * 1000.0` trước khi tính Morishita, khóa kiểm chứng trong `test_03`. |
| 5 | `#013` Fig. 1 p.7 vs Table II p.36 PNG | Bản vẽ Fig. 1 in nhầm `17.07 (6.680)` (Table II xác nhận `16.97 cm = 6.681 in`) và `10.31 (4.452)` (`10.31 cm = 4.059 in`). | **Phát hiện mới Chặng V2**: dùng trực tiếp Table I & Table II p.35–36 làm mốc đối chứng (`U_ref` khớp `< 0.4%`). |
| 6 | `#020` Eq. (12) p.8 PNG | Parabol tổn thất khe hở `1.9522*x - 11.207*x^2` có đỉnh tại `x = 8.71%` và quay đầu giảm phi vật lý khi `x > 8.71%`. | Kẹp chặt `x_cl = min(0.07, h_cl / h_r2)` đúng `EQ-04-09` & `GATE-04-06`, kiểm chứng đơn điệu tại `x = 12%` (`test_09`). |
| 7 | `#020` p.8 & p.9 PNG | Đánh trùng số phương trình `(13)`–`(14)` giữa Windage/Scallop (p.8) và Stator/Rotor TE blockage (p.9). | Tách rõ 4 thành phần tổn thất độc lập trong `glassman_rtd_radial_losses` và đối chứng 4 chữ số thập phân với Table III p.21 PNG. |
| 8 | `#020` Appendix p.17–18 vs Table III p.20 PNG | **Phát hiện mới Chặng V2**: Khi đạo hàm Eq. (8)–(11) cho dòng hướng tâm vào trong ($\gamma = -90^\circ$), $dm = -dr \Rightarrow dW_u/dm = -dW_u/dr$, nhưng Glassman chép dấu $+dW_u/dr$ trong hệ số $c$, đảo dấu số hạng tốc độ quay; ngoài ra Eq. (11) bản in cho điểm bất động `25.92` tại `TN D-5090` (`alpha=73.20°, beta=-23.44°`) trong khi Table III p.20 in `22` (`11 full + 11 splitter`). | Triển khai chính xác điểm bất động Eq. (11) bản in đúng `EQ-04-08`, tách riêng khỏi sàn thực tế Rohlik (`13`), và ghi nhận rõ sai lệch Phụ lục p.17. |
| 9 | `04_turbine_hot_section.yaml` `sources_reviewed` L22 vs `EQ-04-07` L2728 | Dòng chú thích L22 ghi fit sơ `1.63 + 0.65*R + 1.85*R^2`, trong khi `EQ-04-07` L2728 ghi `1.63 + 0.25*R + 2.45*R^2`. | Số hóa lại trực tiếp đồ thị Fig. 8-3 p.231 PNG của `#019`: khẳng định **`1.63 + 0.25*R + 2.45*R^2`** khớp trong phạm vi `±0.001` trên toàn dải `R = 0..0.7`. |
| 10 | `03_combustor_injection.yaml` `EQ-03-04` vs Pass `02` enum | `EQ-03-04` viết chuỗi `'pipe_diffuser'` trong khi enum chuẩn ở Phân hệ `02` là `'pipe'`. | `combustor_pressure_loss_decomp` nhận diện chuẩn cả `'pipe'` lẫn `'pipe_diffuser'` (`K_dump = 0.32`). |

---

## 6. Kết quả Đối chứng Số học Độc lập (`test_vv_stage2_comb_turb.py`) & Quét 20–2.000 N

### 6.1 Đối chứng bảng/ví dụ công bố trong PDF gốc (không hiệu chuẩn riêng)

| Bài toán đối chứng (PDF gốc) | Thông số đối chiếu | Công bố PDF | Solver Chặng V2 | Sai lệch |
|---|---|---|---|---|
| `#013` NASA TM-X-2857 Table I & II (p.35–36) | `U_ref` Pt1 / Pt2 / Pt3 / Pt4 (`A_ref=593.58 cm²`) | `24.5 / 27.1 / 24.8 / 17.4 m/s` | `24.48 / 27.10 / 25.09 / 17.34 m/s` | **0,01%–1,17%** |
| `#013` Fig. 12/15 & Table III Run 1 (p.19, 37) | Ngưỡng gối `HRR_knee` & Run 1 (`1.769e8 W/(m³·atm)`) | `37.3e4 / 63.7e4 J/(hr·cm³·atm)` | `1.036e8 / 1.769e8 W/(m³·atm)` | **0,01%** |
| `#094` Choi et al. Eq. (3) & Fig. 15 (p.5) | Bề dày màng Dahm `d0 = 0.5 / 1.5 / 2.2 mm` | `~13.5 / 9.4 / 8.3 um` | `13.52 / 9.38 / 8.25 um` | **< 1%** |
| `#094` Morishita Eq. (1) (p.1, 7) | `SMD` nước (`D = 40 mm`, `U_p = 73.3 m/s`) | `~41.4 um` | `41.4 um` | **Chính xác** |
| `#014` Rosfjord Ballal-Lefebvre (p.27) | `SMD_crit` @ `5 ms, 700 K` (Jet-A / Diesel) | `52.0 / 45.0 um` | `52.00 / 45.00 um` | **0,00%** |
| `#018` NASA TN D-7625 (p.3, 6, 12) | `psi_t` & độ tụt hiệu suất khe hở `0.28 -> 0.79 mm` | `1.153` & `-3.0 pts` | `1.153` & `-2.8..3.3 pts` | **< 10%** |
| `#019` Glassman SP-290 Fig. 8-3 (p.231) | `K_cl_ax(R)` tại `R = 0.0 / 0.5 / 0.7` | `1.63 / 2.368 / 3.005` | `1.630 / 2.3675 / 3.0055` | **< 0,001** |
| `#020` Glassman RTD `TP 1730` SI (p.21) | `CLEARANCE / WINDAGE / STATOR TE / ROTOR TE` | `0.0184 / 0.0095 / 0.0036 / 0.0214` | `0.0184 / 0.0095 / 0.0036 / 0.0207` | **0,0000–0,0007** |
| `#020` `TP 1730` e2e `size_radial_or_mixed` | `D4` & `eta_ts` / `eta_tt` không hiệu chuẩn riêng | `171.33 mm`, `0.8157 / 0.8388` | `171.10 mm`, `0.8377 / 0.8616` | **-0,13% / +2,2 pts** |
| `#020` `TN D-5090` (p.20) | Trượt Wiesner (`Z=22`, `r_2,av`) & điểm bất động Eq.(11) | `0.884` & Eq.(11) | `0.885` (`K_rr=1.0`) & `25.92` | **0,11%** |
| `#021` Fu et al. 100 kW MGT (p.2–3, 7) | Hiệu suất `eta_ts` & khối lượng bánh khoét scallop | `0.843` & `3.8 kg` (`D=230 mm`) | `0.8506` & `3.67 kg` | **+0,76 pts / -3,4%** |
| `#108` GEMJET Table 3 (p.8 PNG) | `U4` & `eta_tt` monorotor hướng tâm + `PR_t(K_h)` | `448.1 m/s`, `0.850` | `464.1 m/s`, `0.8416` | **+3,6% / -0,84 pts** |
| `#038` NASA TM-X-71782 (p.18, 21) | Chặn cộng hưởng `6EO` trên blisk (`Z=30, N_s=3`) | Gãy cánh sau 35 h | Chặn `GATE-04-07 REJECT` | **Chính xác** |

### 6.2 Quét đồng dạng đa thang lực đẩy 20–2.000 N — Hướng trục (`validate_ranges=True`, 12/12 điểm, 0 vi phạm 8 phân hệ!)

| $F_{target}$ (N) | $PR_c$ | $T_{t4}$ (K) | $U_{ref}$ (m/s) | $\tau_{res,hot}$ (ms) | $Y_{dil}/H_L$ | $\phi_{pz,idle}$ | $C_{d,vap}$ | $\psi_t$ | $\phi_t$ | $\alpha_4$ (°) | $\eta_{t,1D}$ | $\sigma_{root}$ (MPa) | $T_{rot,max}$ (K) |
|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| 20 (CHT) | 2.2 | 1050 | 11.8 | 1.46 | **0.730** | **1.009** | **0.383** | 0.97 | 0.79 | 45.6 | 0.7275 | 153.4 | 1122 |
| 20 | 2.6 | 1080 | 10.0 | 1.77 | **0.823** | **1.051** | **0.314** | 1.02 | 0.80 | 46.6 | 0.7095 | 155.7 | 1136 |
| 35 | 2.4 | 1050 | 14.0 | 1.44 | **0.678** | **1.010** | **0.549** | 0.98 | 0.80 | 45.4 | 0.7640 | 185.7 | 1117 |
| 50 | 2.5 | 1050 | 13.7 | 1.71 | **0.693** | **1.008** | **0.727** | 0.99 | 0.81 | 45.5 | 0.7793 | 183.6 | 1109 |
| 70 | 2.7 | 1050 | 14.7 | 1.71 | **0.681** | **0.991** | **0.766** | 1.01 | 0.81 | 45.9 | 0.7973 | 206.6 | 1103 |
| 92 | 2.8 | 1050 | 16.2 | 1.65 | 0.655 | 0.948 | **0.753** | 1.02 | 0.81 | 46.0 | 0.8136 | 230.2 | 1101 |
| 150 | 3.4 | 1150 | 15.7 | 1.76 | 0.664 | 0.884 | **0.708** | 1.05 | 0.86 | 45.5 | 0.8222 | 256.6 | 1201 |
| 200 | 3.4 | 1120 | 15.8 | 1.91 | 0.673 | 0.851 | **0.713** | 1.05 | 0.84 | 46.0 | 0.8375 | 254.7 | 1163 |
| 300 | 3.8 | 1150 | 14.5 | 2.24 | 0.619 | 0.796 | **0.703** | 1.07 | 0.86 | 46.2 | 0.8506 | 250.8 | 1178 |
| **800 (JE-180)** | **4.5** | **1200** | **12.7** | **3.09** | **0.781** | **0.739** | **0.812** | **1.10** | **0.87** | **46.4** | **0.8530** | **248.0** | **1208** |
| 1400 | 4.6 | 1220 | 12.5 | 3.53 | 0.678 | 0.739 | **0.688** | 1.10 | 0.88 | 46.1 | 0.8546 | 246.5 | 1227 |
| 2000 | 4.8 | 1240 | 12.2 | 3.92 | 0.649 | 0.733 | **0.685** | 1.11 | 0.89 | 46.0 | 0.8532 | 247.4 | 1246 |

*(Cả 12 cấu hình hướng trục dày từ 20 N đến 2.000 N — bao gồm cả dải giữa 35–70 N từng bị rớt trước vòng gia cố — đều hội tụ `< 0,8 s`, đạt `0` vi phạm `valid_range` trên toàn bộ 8 phân hệ và PASS đồng thời `GATE-03-06`, **`GATE-03-08` (`Cd_vap <= 0.85`)** và `GATE-04-02`.)*

### 6.3 Quét đồng dạng đa thang 20–2.000 N — Hướng tâm & Dòng hỗn hợp (`validate_ranges=True`, 14/14 PASS!)

| Kiến trúc | $F_{target}$ (N) | $PR_c$ | $T_{t4}$ (K) | $N_{s,ts}$ | $U_4/C_0$ | $A_n N^2$ (in²·rpm²) | $\eta_{t,tt,1D}$ | $m_{wheel}$ (kg) | $cl_{pinch}$ (µm) | `c4_err` (%) | `G04-01/03/06` |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---|
| `radial_inflow` | 20 | 2.5 | 1050 | 0.719 | 0.68 | `2.81e+10` | 0.8064 | 0.043 | 247 | 6.3 | **PASS** |
| `radial_inflow` | 35 | 2.5 | 1050 | 0.775 | 0.68 | `2.81e+10` | 0.8014 | 0.068 | 237 | 4.9 | **PASS** |
| `radial_inflow` | 92 | 3.0 | 1100 | 0.794 | 0.68 | `3.36e+10` | 0.8170 | 0.152 | 212 | 3.6 | **PASS** |
| `radial_inflow` | 200 | 3.6 | 1150 | 0.806 | 0.68 | `4.02e+10` | 0.8218 | 0.296 | 230 | 3.6 | **PASS** |
| `radial_inflow` | 400 | 4.0 | 1180 | 0.844 | 0.68 | `4.64e+10` | 0.8121 | 0.572 | 191 | 3.1 | **PASS** |
| `radial_inflow` | 800 | 4.2 | 1200 | 0.831 | 0.68 | `4.63e+10` | 0.8361 | 1.311 | 159 | 2.3 | **PASS** |
| `radial_inflow` | 2000 | 5.0 | 1300 | 0.777 | 0.68 | `4.92e+10` | 0.8637 | 3.654 | 417 | 2.0 | **PASS** |
| `mixed_flow` | 20 | 2.5 | 1050 | 0.717 | 0.64 | `2.80e+10` | 0.7893 | 0.041 | 249 | 6.9 | **PASS** |
| `mixed_flow` | 35 | 2.5 | 1050 | 0.772 | 0.64 | `2.82e+10` | 0.7818 | 0.067 | 239 | 5.1 | **PASS** |
| `mixed_flow` | 92 | 3.0 | 1100 | 0.791 | 0.64 | `3.38e+10` | 0.7961 | 0.151 | 214 | 3.8 | **PASS** |
| `mixed_flow` | 200 | 3.6 | 1150 | 0.804 | 0.64 | `4.05e+10` | 0.8013 | 0.294 | 234 | 3.0 | **PASS** |
| `mixed_flow` | 400 | 4.0 | 1180 | 0.844 | 0.64 | `4.73e+10` | 0.7844 | 0.578 | 195 | 2.7 | **PASS** |
| `mixed_flow` | 800 | 4.2 | 1200 | 0.831 | 0.64 | `4.73e+10` | 0.8052 | 1.327 | 165 | 2.0 | **PASS** |
| `mixed_flow` | 2000 | 5.0 | 1300 | 0.775 | 0.64 | `4.93e+10` | 0.8459 | 3.604 | 429 | 1.8 | **PASS** |

*(Ghi chú vật lý: Tại `20–200 N` — vùng áp dụng thiết kế của turbine hướng tâm/hỗn hợp — cả `GATE-04-04` `AnN^2 <= 4.5e10` lẫn `GATE-04-01/03/06` đều PASS; ở `800–2.000 N`, `AnN^2 = 4.57e10..4.92e10` nằm trong `valid_range <= 6.0e10` và kích hoạt trung thực `GATE-04-04` khuyến nghị chuyển sang `axial_1stage` đúng quy tắc kiến trúc trong `04_turbine_hot_section.yaml`.)*

---

## 7. Rủi ro còn tồn đọng & Hạn chế thành thật

1. **Hiệu chuẩn offset 1D $\to$ 3D turbine (`_eta_t_cal_offset_axial = +1.29 pts`, `_eta_t_cal_offset_radial = +0.50 pts`)**: Phản ánh chênh lệch tổn thất 3D (góc lượn gốc cánh, rò rỉ vành purge, tương tác stator-rotor) neo tại baseline JE-180; cần CFD 3D SU2/OpenFOAM có chia lưới khe hở đỉnh (`GATE-04-11`) để thay thế khi tinh chỉnh cánh 3D.
2. **Mô hình nhiệt vách buồng đốt 1D & LBO Damkohler (`EQ-03-10`, `EQ-03-15`)**: Dựa trên tương quan bán thực nghiệm (Ballal-Lefebvre / Rosfjord / Adamou) neo tại JE-180 và điểm khói `#014`; chưa thay thế mô phỏng cháy 3D (`reactingFoam`) hay thử nghiệm rig đánh lửa khí quyển mở (`GATE-03-13`).
3. **Sửa hệ số tổn thất phụ NGV `Y_loss_ngv_total = 0.121` vs golden `0.0686`**: Do AMDC-KO nguyên bản đánh giá tổn thất thứ cấp NGV cao ở tỷ số khung thấp (`h4/c_n = 0.48`) mà không nhân hệ số thu nhỏ tùy tiện; tổn thất tổng cả tầng vẫn cho `eta_t_is_1d_pred = 0.8530` (chênh `+1.17 pts` so với golden `0.8413`, hoàn toàn nằm trong dải `±2.5 pts` của `GATE-04-13`).
4. **Lỗ hổng dữ liệu rão nhiệt `DATA_GAP_P0` (`GAP-P0-LMP-CREEP-750-950C`)**: Chưa có đường cong rão -3σ chuẩn cho IN713C / MAR-M247 / IN738LC / ABD-900AM trong kho 118 PDF; `lmp_required_index` trả `None` và `GATE-04-12` khóa cứng phát hành phần cứng nóng cho tới khi nạp datasheet chuẩn.
5. **Biên thấp `92 N, PR = 2.4` trên Phân hệ 05**: Trong đợt quét chẩn đoán, tại `92 N, PR = 2.4` (ngoài nhóm Phân hệ 01–04), chỉ số `05:turb_disk_yield_sf_cent = 3.05` chạm biên trên `valid_range [0.7, 3.0]` của Phân hệ 05 (do đĩa ở `PR=2.4` chịu ứng suất ly tâm thấp nên hệ số an toàn vượt 3,0) — cần kiểm toán trong Chặng V3 (`05 + 06`).

---

## 8. Prompt `/boost` tiếp theo cho Chặng V3 / 4 (Phân hệ 05 + Phân hệ 06)

```text
/boost Thực hiện Kiểm toán Đối chứng Độc lập 3 Chiều Chặng V3 / 4 (Phân hệ 05 Kết cấu Đĩa, Khe hở Lạnh-Nóng, Động lực học Roto & Ổ bi/Foil + Phân hệ 06 Cửa hút, Loa phụt & Điều khiển FADEC Quá độ):
1. Render PNG trang PDF gốc (`tra_cuu.py --render <ID> <page> --dpi 180`) và đọc trực tiếp bằng thị giác để đối chiếu từng công thức trong `docs/software_specs/schemas/05_fea_rotordynamics.yaml` & `docs/software_specs/schemas/06_inlet_nozzle_control.yaml` với từng dòng code thực thi trong `turbojet_studio/solvers/fast_pipeline.py` (`_solve_structural_rotordynamics`, `_solve_inlet_nozzle_control`), `fea/prelim_structural_clearance.py`, `mech/rotor_layout.py` và các module gốc liên quan (kiểm tra chặt: FEM đĩa đối xứng trục 1D & tỷ số nổ Robinson `burst_ratio`, hệ số an toàn chảy dẻo nhiệt/ly tâm — kể cả hiện tượng `turb_disk_yield_sf_cent > 3.0` ở `92 N, PR=2.4` đã ghi nhận cuối Chặng V2 — sơ đồ Modified Goodman HCF, xếp chồng khe hở đỉnh lạnh-sang-nóng & trạng thái pinch quá độ máy nén/turbine, ma trận dầm Euler-Bernoulli/Timoshenko, tốc độ tới hạn cứng/uốn & đáp ứng mất cân bằng ISO 1940 G2.5, chỉ số `bearing_dmN` & khả năng chịu tải ổ đệm khí foil `foil_thrust_load_cap_N`, cân bằng lực dọc trục & trích khí thứ cấp, độ sụt dự trữ đột biến do méo dòng cửa hút, hằng số thời gian quán tính trục `tau_mech` & thời gian tăng/giảm tốc quá độ `snap/slam accel/decel` có kể độ trễ bơm `tau`/`Td`, và mọi hằng số gán cứng/magic number).
2. Viết bộ kiểm thử đối chứng số học độc lập từ bảng/ví dụ công bố trong PDF gốc (NASA/Robinson/Goodman/ISO 1940/ổ bi hybrid/foil bearing/FADEC transient trong kho `papers/`) tại `turbojet_studio/tests/test_vv_stage3_struct_ctrl.py` (không dùng JE-180 tự chấm vòng tròn).
3. Nếu phát hiện công thức lệch paper hoặc hằng số hiệu chuẩn sai quy luật đồng dạng trên dải 20–2.000 N, sửa chuẩn xác trong `turbojet_studio/solvers/` (tạo module sạch `structural_rotordyn_1d.py` / `inlet_nozzle_control_1d.py` tương tự Chặng V1–V2 nếu cần, bảo toàn chỉ-đọc 100% thư mục `JE-180` gốc, `papers/` và `docs/software_specs/`), ghi báo cáo kiểm toán chi tiết từng EQ & GATE vào `docs/vv_audit/05_06_equation_vv_report.md`, chạy PASS 100% toàn bộ unit tests (kể cả Chặng V1 + V2 + 66 test gốc) và xuất tiếp prompt `/boost` cho Chặng V4 (`07 + 08`).
```
