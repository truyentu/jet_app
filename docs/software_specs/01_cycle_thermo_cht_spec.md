# Đặc tả Kỹ thuật Phần mềm — Đợt 1 (`01_cycle_thermo_cht`): Chu trình Brayton 0D Khí thực, Off-Design, Quy luật Tỷ lệ (20–2.000 N), Truyền nhiệt CHT Nội bộ & Hạch toán Dòng phụ / Bôi trơn

> **Mã phân hệ (`subsystem_id`):** `01_cycle_thermo_cht` · **Đợt (`pass_id`):** `01 / 08` · **Phiên bản Schema:** `1.0`  
> **Ngày chốt:** `2026-12-09` · **Trạng thái kiểm chứng:** `VERIFIED_LOCAL_PDF` *(15 PDF rà soát trực tiếp + xác thực `SHA-256` MATCH + 18 trang render PNG 180 DPI)*  
> **Lược đồ máy đọc tương ứng:** [`schemas/01_cycle_thermo_cht.yaml`](schemas/01_cycle_thermo_cht.yaml)  
> **Hợp đồng tham chiếu:** [`00_SCHEMA_CONTRACT.md`](00_SCHEMA_CONTRACT.md) · **Golden Benchmark:** [`JE-180`](../spec-engine-baseline.md) (`cycle/on_design.py`, `cycle/off_design.py`, `cycle/design_point.json`, `cycle/corner_loads.json`, `cycle/validation_report.json`)

---

## 1. Từ điển Thông số & Biên thiết kế

### 1.1. Quy ước Trạm Khí động & Phân khúc Quy mô `20–2.000 N`

Phân hệ `01_cycle_thermo_cht` giữ **quy ước đánh số trạm khí động bất biến** khớp 100% [`cycle/on_design.py`](../../cycle/on_design.py) và [`00_SCHEMA_CONTRACT.md`](00_SCHEMA_CONTRACT.md):

| Trạm | Vị trí vật lý | Các biến trạng thái chính | Ghi chú kiểm soát sai lệch |
|---|---|---|---|
| `0` | Khí quyển tĩnh tự do | `alt_m`, `M0`, `delta_T_isa_K`, `T0_K`, `P0_Pa` | Hỗ trợ ngày chuẩn ISA, Hot-Day (`+35 K`) & Cold-Day (`-40 K`, kẹp sàn bình lưu `T0_K >= 190 K` theo MIL-STD-210C) |
| `2` | Cửa vào máy nén | `Tt2_K`, `Pt2_Pa`, `pi_inlet`, `rni_inlet` | Tách `pi_inlet` (`06_inlet_nozzle_control`) khỏi tổn thất nén |
| `3` | Cửa ra máy nén / khuếch tán | `Tt3_K`, `Pt3_Pa`, `PR_c`, `D2_imp_m`, `eta_c_is`, `eta_c_diabatic_app` | Phân tách hiệu suất đoạn nhiệt (`eta_c_is`) vs biểu kiến có CHT (`eta_c_diabatic_app`) |
| `4` | Cửa ra buồng đốt / cửa vào NGV | `Tt4_K`, `Pt4_Pa`, `far_combustor`, `Q_ht_comb_W`, `A4_ngv_throat_m2`, `ngv_flow_capacity_SI` | Lưu lượng tuốc-bin $\dot{m}_t = \dot{m}_a(1 - b_{\text{sec}}) + \dot{m}_{f,\text{comb}}$ |
| `5` | Cửa ra tuốc-bin (**Trạm EGT chuẩn**) | `Tt5_K`, `Pt5_Pa`, `PR_t`, `eta_t_is`, `eta_t_diabatic_app` | **Bắt buộc** định nghĩa $EGT \equiv T_{t5}$ tổng (chặn lỗi `#002` PT 27) và tách hiệu suất giãn nở có CHT (`eta_t_diabatic_app`) |
| `9` | Miệng ra vòi phụt hội tụ cố định | `T9_K`, `P9`, `V9_m_s`, `M9`, `NPR`, `A9_geom_m2` | `T9_K` là nhiệt độ **tĩnh** miệng vòi, nhỏ hơn `Tt5_K` ~140–150 K khi choke |

Phân tầng quy mô phần mềm bao phủ hai phân khúc đã tổng hợp trong `#001` (Czarnecki 2025, tr. 1, 7, `TỔNG QUAN`) và các mốc thực nghiệm trong kho:

| Phân khúc trong phần mềm | Dải lực đẩy SLS | Lưu lượng khí $\dot{m}_a$ | Đặc trưng nhiệt–khí động chi phối (Bằng chứng PDF gốc) |
|---|---:|---:|---|
| **Micro-Turbojet** | `20 – 445 N` | `0,03 – 1,0 kg/s` | $PR_c \approx 2,0\text{–}4,0$, $\eta_{c,\text{is}} \approx 0,62\text{–}0,78$, $\eta_{\text{th}} \approx 6\text{–}14\%$; **CHT nội bộ đáng kể** (`#085` tr. 8 PNG, `#087` tr. 6 PNG, `#088` tr. 4 PNG); bôi trơn *total-loss fuel-oil* chiếm tới `5–8,3%` nhiên liệu đốt (`#089` tr. 3, 14 PNG). Mốc đối chứng: JetCat P80 `92 N` (`#004` tr. 4), Benini `200 N` (`#086` tr. 4 PNG), JetCat P300-RX `300 N` (`#089` tr. 4). |
| **Small-Turbojet** | `445 – 2.000 N` | `1,0 – 4,5 kg/s` | $PR_c \approx 3,8\text{–}5,2$ (1 tầng nén ly tâm/dòng hỗn hợp, `#007` tr. 104 đạt `4,68` trên rig lạnh), $T_{t4} = 1.150\text{–}1.273\text{ K}$ không làm mát (`#039` tr. 21 PNG, `#040` tr. 5), $\eta_{\text{th}} \approx 16\text{–}24\%$; tổn thất nhiệt vỏ `~2–6%`; cho phép chọn bôi trơn *metered fuel-oil* (`2–5%`) hoặc bầu dầu kín (`0%`, `#001` tr. 7). Mốc đối chứng: Golden `JE-180` (`800 N`), NASA Expendable `2.230–3.120 N` (`#040` Table I–II tr. 19–20 PNG, *cận trên 4 tầng hướng trục*). |

### 1.2. Từ điển Thông số Chuẩn (59 biến, khớp 100% `01_cycle_thermo_cht.yaml`)

> *Ghi chú Bus dùng chung & Dải hợp lệ:* Các biến đánh dấu **[BUS]** khớp 100% tên, đơn vị và phân hệ sở hữu (`owner_subsystem`) trong Bảng Canonical Cross-Subsystem Bus của [`00_SCHEMA_CONTRACT.md`](00_SCHEMA_CONTRACT.md) (25/25 biến chạm Đợt 1, gồm cả `D2_imp_m` dùng cho quy luật tỷ lệ & CHT). Mọi `valid_range` đã được **kiểm thử bao trọn toàn bộ miền off-design `CP-1..CP-10`** (`20 N` không tải `50% N` / trần `15 km` tới `2.000 N` `SL M=1,2` Hot-Day `+35 K` / Cold-Day `-40 K` / `107%` quá tốc). Giá trị `JE-180 Golden` trích trực tiếp từ [`cycle/design_point.json`](../../cycle/design_point.json) và [`cycle/corner_loads.json`](../../cycle/corner_loads.json).

| Tên biến (`name`) | Đơn vị (`unit`) | Loại (`kind`) | Dải hợp lệ toàn miền `20–2.000 N` | `JE-180` Golden | Chủ sở hữu (`owner`) | Vai trò tối ưu (`optimization_role`) | Căn cứ chính (`#ID`, trang) |
|---|---|---|---:|---:|---|---|---|
| `F_sls_target_N` **[BUS]** | `N` | `input` | `[20.0, 2000.0]` | `800.0` | `01` | `fixed_requirement` | `#001` tr.1,7; `#004` tr.4; `#086` tr.4; `#089` tr.4; `#040` tr.19–20 |
| `OD_max_m` **[BUS]** | `m` | `input` | `[0.055, 0.350]` | `0.220` | `01` | `fixed_requirement` | `#001` tr.5–6; `#089` tr.4 (`0.132`); `#039` tr.3 (`0.290`) |
| `alt_m` **[BUS]** | `m` | `input` | `[-500.0, 15000.0]` | `0.0` | `01` | `fixed_requirement` | `#040` tr.5,20 (`0–9.144 m`); `#089` tr.12,15 (`0–3 km`) |
| `M0` **[BUS]** | `dimensionless` | `input` | `[0.0, 1.2]` | `0.0` | `01` | `fixed_requirement` | `#040` tr.5,13,20 (`0–1,24`) |
| `delta_T_isa_K` | `K` | `input` | `[-40.0, 35.0]` | `0.0` | `01` | `fixed_requirement` | `#090` tr.8,18; `#040` tr.19–20 |
| `T0_K`, `P0_Pa` | `K`, `Pa` | `derived` | `[190,335]`, `[12k,110k]` | `288.15`, `101325.0` | `01` | `computed_state` | `#086` tr.3; `#040` tr.19 (kẹp sàn `T0 >= 190 K`) |
| `pi_inlet` | `dimensionless` | `input` | `[0.88, 1.00]` | `0.990` | `06` | `computed_state` | `#040` tr.19 (`0.95/0.99`); `#086` tr.3 (`0.97`) |
| `Tt2_K`, `Pt2_Pa` | `K`, `Pa` | `derived` | `[190,430]`, `[10k,270k]` | `288.15`, `100311.75` | `01` | `computed_state` | `#040` tr.19 Table I |
| `rni_inlet`, `rni_threshold` | `dimensionless` | `derived`/`constant` | `[0.10,2.50]` / `[0.35,0.75]` | `0.990` / `0.50` | `01` | `computed_state`/`fixed` | `#040` tr.16–17,20,30–31 PNG (`RNI<0.50`) |
| `D2_imp_m` **[BUS]** | `m` | `input` | `[0.030, 0.280]` | `0.158` | `02` | `computed_state` | `#086` tr.4 (`0.129`); `#087` tr.4–6; `#007` tr.21,104 |
| `mdot_air_kg_s` **[BUS]** | `kg/s` | `design_var` | `[0.008, 6.50]` | `1.348827` | `01` | `numerical_optimizer` | `#001` tr.7; `#086` tr.3; `#089` tr.4; `#040` tr.19 |
| `PR_c` **[BUS]** | `dimensionless` | `design_var` | `[1.5, 6.0]` | `4.50` | `01` | `numerical_optimizer` | `#001` tr.5; `#007` tr.21,104 (`4.68`); `#086` tr.4; `#089` tr.4 |
| `eta_c_is` **[BUS]** | `dimensionless` | `input` | `[0.55, 0.86]` | `0.78` | `02` | `computed_state` | `#085` tr.8 Fig.13 PNG; `#086` tr.3; `#040` tr.11,20; `#007` tr.104 |
| `eta_c_diabatic_app` | `dimensionless` | `derived` | `[0.45, 0.86]` | `0.78` | `01` | `computed_state` | `#085` tr.8 Fig.12 PNG; `#087` tr.6 Table 3 & prose PNG |
| `Tt3_K`, `Pt3_Pa` **[BUS]** | `K`, `Pa` | `derived` | `[250,750]`, `[20k,1.5M]` | `484.593`, `451402.88` | `01` | `computed_state` | `#086` tr.4 Table 1; `#040` tr.19 Table I |
| `W_c_W`, `W_t_W` | `W` | `derived` | `[500,1.8M]`, `[520,1.85M]` | `268563.09`, `274175.72` | `01` | `computed_state` | `#087` tr.6 Tables 3–4 PNG; `JE-180` |
| `secondary_air_bleed_frac` **[BUS]** | `dimensionless` | `input` | `[0.0, 0.06]` | `0.025` | `05` | `computed_state` | `#089` tr.1,3,15–16 Fig.23 PNG (`3%`); `#039` tr.13 |
| `bearing_lube_fuel_frac` **[BUS]** | `dimensionless` | `input` | `[0.0, 0.10]` | `0.030` | `05` | `computed_state` | `#089` tr.3,14–16 PNG (`1/12=8.33%` comb); `#001` tr.7 |
| `combustor_dp_frac` **[BUS]** | `dimensionless` | `input` | `[0.02, 0.12]` | `0.050` | `03` | `computed_state` | `#040` tr.19 (`0.063`); `#086` tr.3–4 (`0.061`) |
| `eta_b` | `dimensionless` | `input` | `[0.85, 0.995]` | `0.96` | `03` | `computed_state` | `#040` tr.19 (`0.96`); `#086` tr.3 (`0.94`); `#089` tr.1 (`0.90`) |
| `combustor_heat_loss_frac` **[BUS]**, `Q_ht_comb_W` | `-`, `W` | `input`/`derived` | `[0.0, 0.20]`, `[0, 120k]` | `0.030`, `34188.9` | `01` | `computed_state` | `#088` tr.3–4 Eq.(2) & Figs.2,5 PNG; `#090` tr.5 |
| `fuel_lhv_J_kg`, `fuel_type` | `J/kg`, `enum` | `input` | `[38e6,46e6]`, `null` | `43.1e6`, `"Jet-A"` | `01` | `fixed` / `llm_discrete` | `#040` tr.19; `#086` tr.3; `#004` tr.5; `#090` tr.2,18 |
| `Tt4_K` **[BUS]** | `K` | `design_var` | `[800.0, 1400.0]` | `1200.0` | `01` | `numerical_optimizer` | `#086` tr.4 (`950`); `#039` tr.21 (`1255`); `#040` tr.5 (`1272`); `#088` tr.3 (`1175`) |
| `Pt4_Pa` **[BUS]** | `Pa` | `derived` | `[18000.0, 1450000.0]` | `428832.73` | `01` | `computed_state` | `#040` tr.19; `#086` tr.4 |
| `far_combustor` | `dimensionless` | `derived` | `[0.008, 0.045]` | `0.020945` | `01` | `computed_state` | `#040` tr.19 (`0.0183`); `#086` tr.4 (`0.0137`) |
| `mdot_fuel_comb_kg_s` **[BUS]** | `kg/s` | `output` | `[0.0001, 0.160]` | `0.027545` | `01` | `computed_state` | `#004` tr.4; `#089` tr.14–16 PNG |
| `mdot_fuel_total_tank_kg_s` | `kg/s` | `output` | `[0.0001, 0.180]` | `0.028371` | `01` | `computed_state` | `#089` tr.3,14–16 PNG |
| `eta_t_is` **[BUS]**, `eta_t_diabatic_app` | `dimensionless` | `input`/`derived` | `[0.65,0.90]`, `[0.55,0.90]` | `0.84`, `0.84` | `04`, `01` | `computed_state` | `#086` tr.3 (`0.80`); `#088` tr.3–4 (`0.80→0.75`); `#040` tr.19 (`0.88`) |
| `eta_m`, `P_elec_W` | `dimensionless`, `W` | `input` | `[0.94,0.995]`, `[0,5000]` | `0.985`, `1500.0` | `05`, `01` | `computed`/`fixed` | `#040` tr.19; `#090` tr.18; `JE-180` |
| `PR_t`, `A4_ngv_throat_m2` **[BUS]**, `ngv_flow_capacity_SI` | `-`, `m2`, `kg*sqrt(K)/(s*Pa)` | `derived` | `[1.15,3.5]`, `[1e-4,0.015]`, `[2e-6,5e-4]` | `2.16598`, `0.002959`, `1.08459e-4` | `01`, `04`, `01` | `computed_state` | `#039` tr.3,21; `#040` tr.19; `#086` tr.4 |
| `Tt5_K`, `Pt5_Pa` **[BUS]** | `K`, `Pa` | `output`/`derived` | `[500,1260]`, `[12k,700k]` | `1029.91`, `197985.25` | `01` | `computed_state` | `#001` tr.5 (`<=1123.15 K` rated); `#040` tr.19–20; `#089` tr.13–14 |
| `nozzle_eff`, `nozzle_discharge_coeff` | `dimensionless` | `input` | `[0.90,0.995]`, `[0.92,0.995]` | `0.970225`, `0.980` | `06` | `computed_state` | `#086` tr.3; `#040` tr.13,19–20 |
| `NPR`, `T9_K`, `V9_m_s`, `A9_geom_m2` **[BUS]** | `-`, `K`, `m/s`, `m2` | `derived`/`design_var` | `[1.01,6]`, `[450,1150]`, `[80,850]`, `[2e-4,0.025]` | `1.95396`, `885.47`, `581.56`, `0.005716` | `01` | `computed`/`num_opt` | `#040` tr.19; `#039` tr.3; `#086` tr.3–4 |
| `F_net_N`, `specific_thrust_N_s_kg`, `eta_th` | `N`, `N*s/kg`, `-` | `output` | `[0.5,3400]`, `[50,850]`, `[0.01,0.35]` | `800.0`, `593.108`, `0.19125` | `01` | `computed_state` | `#004` tr.1,4–5,12; `#086` tr.4,14 PNG; `#040` tr.19–20 |
| `tsfc_comb_kg_N_h`, `tsfc_total_tank_kg_N_h` **[BUS]** | `kg/(N*h)` | `output` | `[0.090,0.800]`, `[0.090,0.880]` | `0.123953`, `0.127672` | `01` | `computed_state` | `#004` tr.1,12; `#040` tr.19–20; `#089` tr.3,14–16 PNG; `GAP-P0-OEM12` |
| `SM_0D_pct` | `pct` | `output` | `[5.0, 50.0]` | `21.34` | `01` | `computed_state` | `#007` tr.21,104 Table 5 (`SM_rig=7.5%` vs `12%` CFD) |
| `stator_thermal_break_m` **[BUS]** | `m` | `design_var` | `[0.0, 0.010]` | `0.0025` | `05` | `llm_discrete` | `#087` tr.4,6 Table 2 & Fig.10 PNG (`2 mm` cắt 60% nhiệt) |
| `Q_ht_comp_W`, `Q_ht_turb_W`, `cht_coupling_enabled` | `W`, `W`, `bool` | `derived`/`input` | `[0,20k]`, `[-35k,0]`, `null` | `0.0`, `0.0`, `false` | `01` | `computed`/`llm_discrete` | `#087` tr.4–6 Tables 2–4 PNG; `#088` tr.2–4 Figs.2–5 PNG |

---

## 2. Mô hình Vật lý, Công thức & Bằng chứng PDF gốc

### 2.1. Tổng hợp Bằng chứng PDF gốc (Tách rạch ròi Tác giả Chứng minh vs Quy chuẩn Phần mềm)

| `#ID` | Tác giả / Năm | Mức kiểm chứng | Trang xác thực (`PNG`) | **Tác giả đã chứng minh (PDF gốc)** | **Quy chuẩn áp dụng cho phần mềm `20–2.000 N`** |
|---|---|---|---|---|---|
| **`#001`** | Czarnecki (2025) | `TỔNG QUAN` | `1–7` | Khảo sát 83 động cơ micro-turbojet 25 năm: phân ngưỡng `Micro <= 44,5 daN (<=1 kg/s)` vs `Small <= 445 daN (<=10 kg/s)` (tr. 7), trần kết cấu `EGT = 850 °C` (tr. 5), giới hạn 1 tầng hobby `PR < 4` (tr. 5), mốc `T/W ~ 10:1` & nhiên liệu `~1/30 daN` (tr. 5, 7). | Làm thang phân loại lớp động cơ tự động (`Micro` kích hoạt cảnh báo CHT & bôi trơn *total-loss*; `Small` mở tùy chọn bầu dầu kín), khóa trần `GATE-01-05 (Tt5 <= 1123,15 K)`. |
| **`#002`** | Aksoy & Son (2026) | `0D/1D + MÔ PHỎNG` | `1, 3–7, 13` | Mô phỏng AMT Olympus HP (`230 N`), nêu xu hướng cực tiểu lực đẩy cận âm quanh `M = 0,4–0,6` (tr. 7, 13). **Kiểm toán PDF phát hiện 3 lỗi nhiệt động chí mạng** (PT 8 đặt $\eta_b$ ở mẫu số tr. 4; PT 12 dùng $W_t = W_c/\text{BWR}$ với `BWR = 0,67–0,81` tr. 5, 7; PT 27 gọi tĩnh $T_5$ là EGT tr. 6) + tỷ lệ mật độ thô tr. 5. | **CẤM TUYỆT ĐỐI dùng mọi phương trình từ `#002`** (kiểm dịch ở Mục 5 & `pitfalls_and_exclusions`). Phần mềm chỉ giữ hiện tượng vật lý *subsonic thrust dip* đã kiểm chứng độc lập bằng `off_design.py` (`CP-3`). |
| **`#003`** | Golla (2026) | `0D/1D + CFD/FEA` | `1–4, 15` | Báo cáo sinh viên Zenodo trình bày chuỗi tính Brayton lý tưởng → CAD → CFD/FEA → in mẫu nhựa ở `0,8 kg/s, TIT 1.200 K, PR 2,198`; không có chạy nổ nóng công nghiệp. | Chỉ tham khảo ngữ cảnh luồng công cụ; **không dùng** làm chuẩn nhiệt động hay định cỡ công nghiệp. |
| **`#004`** | Kilic et al. (2026) | `ENGINE HOT-FIRE + MÔ PHỎNG` | `1–5, 12, 14` | Đo thực nghiệm trực tiếp JetCat P80 trên bệ tĩnh (`9–92 N`, báo cáo `PR 0,95–3,5` có lệch 0 cảm biến không tải `<1,0` tr. 4, nhiên liệu `0,000969–0,00479 kg/s`, `LHV = 42,8 MJ/kg` tr. 5, `EGT 503–613 °C`, `SFC 0,178–0,466 kg/(N·h)`, $\eta_{\text{th}} = 1,13\text{–}8,37\%$, Bảng 2 tr. 4 & Bảng 8 tr. 12) + tối ưu ANN/MOGA/MOPSO/MOGWO. Không đo lưu lượng khí $\dot{m}_a$. | Dùng làm điểm kiểm chuẩn `ENGINE HOT-FIRE` ở đầu thấp (`~90 N`) cho bộ giải 0D khí thực (sai số kiểm chứng trên `JE-180` là `+2,67%` lực đẩy, `-2,60%` TSFC). |
| **`#085`** | Epstein (2004) | `TỔNG QUAN + 0D/1D + RIG TEST` | `1–8, 12, 15–16, 21` (**PNG: `5, 8, 12`**) | Quy luật tỷ lệ *cube-square* ($F \sim D^2, m \sim D^3 \Rightarrow T/W \sim 1/D$, tr. 2), Re thấp $10^3\text{–}10^5$ (tr. 3, 7), **Hình 12 tr. 8 PNG**: suy giảm $PR/PR_{\text{ad}}$ và $\eta/\eta_{\text{ad}}$ theo tỷ số nhiệt/công $Q/W$, **Hình 13 tr. 8 PNG**: đồ thị $\eta_{\text{poly}}$ máy nén theo lưu lượng hiệu chỉnh $10^{-4}\text{–}10^3\text{ kg/s}$. **PNG xác nhận lỗi font Symbol `µm → mm` (1.000×)** trên tr. 5, 8, 12. | Cung cấp nền tảng quy luật tỷ lệ `20–2.000 N` (`EQ-01-20`) và hàm suy giảm máy nén không đoạn nhiệt (`EQ-01-06`). **Cấm** ngoại suy phần cứng MEMS silicon/ổ khí `10–100 W` sang turbojet kim loại. |
| **`#086`** | Benini & Giacometti (2007) | `0D/1D + CFD/FEA + ENGINE HOT-FIRE` | `1–5, 7, 12–14` (**PNG: `4, 14`**) | Thiết kế & chạy nổ **>500 giờ** turbojet `200 N` (`PR = 2,66 @ 60.000 rpm`, `TIT = 950 K`, $\dot{m}_a = 0,53\text{ kg/s}$, $D_2 = 129\text{ mm}$, $F_s = 377\text{ m/s}$, $\eta_{\text{th}} = 12\%$, Bảng 1 tr. 4 PNG & Hình 13 tr. 14 PNG); dùng khí bán lý tưởng $c_p(T, \phi)$ (tr. 3); nêu rõ nâng PR/TIT đòi hỏi siêu hợp kim Niken/gốm (tr. 14). | Điểm kiểm chuẩn `ENGINE HOT-FIRE` hạng `200 N` và bằng chứng khóa chuyển vật liệu rotor tuốc-bin khi `Tt4_K > 1.000 K`. |
| **`#087`** | Verstraete et al. (2007) | `CFD/FEA` | `1–7` (**PNG: `4, 6`**) | CHT 3D trên MGT `D2 = 10/20/40 mm` (Bảng 2–4 tr. 4, 6 PNG; ký hiệu tr. 7 xác nhận $\eta$ đa biến): tách 3 kênh nhiệt (trục $\sim D_2$, khoang đĩa $\sim D_2^2$, stator khuếch tán–NGV), chứng minh $Q = C_1 D_2 + C_2 D_2^2$ (PT 9 tr. 5), hiệu suất nén đa biến $\eta_{t-t}$ giảm **0,7–1,7 điểm %** so với đoạn nhiệt khi vỏ shroud đẳng nhiệt (Bảng 3 tr. 6 PNG) và giảm **3,9 điểm %** so với đoạn nhiệt (`75,1% → 71,2%`, tức `-3,2` điểm so với vỏ làm mát, văn bản tr. 6 PNG); chèn **khe cách nhiệt 2 mm trong stator cắt 60% dòng nhiệt sang khuếch tán (`140 → 56 W`)** và giảm tổn thất NGV `208 → 128 W` (Hình 10 tr. 6 PNG). | Đưa trực tiếp `EQ-01-18` (sửa lỗi in thiếu `/4` và nhầm gọi độ dẫn `W/K` là "nhiệt trở" ở văn bản tr. 4, đã kiểm khớp số `0,079 W/K`) và biến thiết kế `stator_thermal_break_m` vào mạng nhiệt CHT. |
| **`#088`** | Verstraete & Bowkett (2015) | `0D/1D + MÔ PHỎNG` | `1–4` (**PNG: `3, 4`**; *tr. 5 chỉ là tài liệu tham khảo*) | Mạng nhiệt tập trung 1D (`Biot < 0,1` chia 3 nút/bánh công tác tr. 2, `Nu = 0,0695 Pr^(1/3) Re^(4/5)` PT 1 tr. 2, khớp `<2%` với CHT 3D Park et al.); định nghĩa $\eta_{\text{CC,eff}} = \eta_{\text{CC}} - Q_{\text{CC}}/(\dot{m}_f \cdot \text{LHV})$ (PT 2 tr. 3 PNG); bố trí kiểu **micro-turbojet (đặt buồng đốt giữa nén và tuốc-bin)** làm tổn thất nhiệt tuốc-bin tăng **`39 → 195 W`**, hạ hiệu suất đa biến tuốc-bin `80% → 78,6% → 75%`, tổn thất vỏ ngoài lên `443 W`, hạ công suất `2%` (`1.109 → 1.086 W`) và hạ **tương đối** $\eta_{\text{th}}$ `3,2%` (`6,3% → 6,1%`, tức `-0,2` điểm %, Hình 2–5 tr. 3–4 PNG); quy mô $\dot{m} \ge 0,32\text{ kg/s}$ làm đường cong CHT gần như phẳng (Hình 3–4 tr. 4 PNG). | Làm kiến trúc lõi cho **module 1D Lumped-Capacitance CHT** đối xứng cả máy nén và tuốc-bin (`EQ-01-05`, `06`, `08`, `10`, `19`), tự động khuyến nghị bật CHT khi `F_sls_target_N < 300 N` (`GATE-01-13`). |
| **`#089`** | Lee et al. KARI (2024) | `CFD/FEA + ENGINE HOT-FIRE` | `1–4, 12–17` (**PNG: `12, 13, 14, 15`**) | CFD toàn động cơ + đo nổ mặt đất & buồng độ cao `0–3 km` (AETF) trên **JetCat P300-RX** (`300 N, PR 3,55, 0,5 kg/s, 12 ống bay hơi + 1/13 ống bôi trơn pha 5% dầu, 3% khí trích thứ cấp`): bỏ dòng bôi trơn gây sai lệch **`7%` nhiên liệu và `10%` TSFC** (giảm còn `1%` và `2,8%` sau hiệu chỉnh, tr. 14–15 PNG); đo EGT 1 điểm gần thành sai **`>10%` tới `200 K (24%)`** dưới `70.000 rpm` so với trung bình mặt cắt (Hình 20 tr. 14 PNG); trích khí 3% cố định gây lệch `~3%` nhiên liệu ở `50.000 rpm` (Hình 23 tr. 15 PNG). **PNG phát hiện lỗi in PT (5)–(6) tr. 12–13**. | Khóa cứng hạch toán kép `mdot_fuel_comb_kg_s` vs `mdot_fuel_total_tank_kg_s` và `tsfc_comb_kg_N_h` vs `tsfc_total_tank_kg_N_h` (`EQ-01-13`, `GATE-01-11`), tùy chọn trích khí biến thiên theo chênh áp (`EQ-01-07`), và cảnh báo sai số EGT 1 điểm (`GATE-01-14`). |
| **`#090`** | Shehata & Schoen (2025) | `TỔNG QUAN` | `1–2, 5, 8, 15, 18` | Tổng quan đo lường MTE: tổn thất nhiệt vỏ & khe hở đỉnh tăng khi thu nhỏ (tr. 5), sai lệch bức xạ/hệ số hồi phục nhiệt độ EGT & nhiễu EMI gần ECU (tr. 8), tiêu chuẩn ổn định đo tĩnh (`RPM ±0,5`, `EGT ±5 °C` trong `30–60 s`, tr. 8), lỗ hổng đo `TIT` tại chỗ và thiếu dữ liệu chạy bền `50–100 h` (tr. 8, 18). | Đưa biên bất định đo kiểm EGT/TIT, chuẩn hiệu chỉnh ngày tiêu chuẩn (`delta_T_isa_K`), và cờ cảnh báo chưa xác thực bền dài hạn vào báo cáo xuất của phần mềm. |
| **`#039`** | Dengler & Macioce NASA (1976) | `ENGINE HOT-FIRE` | `1–3, 6, 9, 13, 21` (**PNG: `21`**) | Chạy nổ `157 h` / 4 động cơ expendable (`2.669 N, OD 290 mm, TIT <= 1.255 K`), trích khí máy nén làm mát ổ bi sau (tr. 13), nhiệt độ ổ bi ổn định `367/461 K` (tr. 21 PNG), mở cổ NGV điều chỉnh đường làm việc (tr. 3, 21). | Khóa trần TIT hợp kim không làm mát, bằng chứng thực chiến về khí trích thứ cấp (`secondary_air_bleed_frac`) và độ nhạy cổ `A4_ngv_throat_m2`. |
| **`#040`** | Dengler & Macioce NASA (1976) | `ENGINE HOT-FIRE` | `1, 5, 11–13, 16–17, 19–20, 30–31` (**PNG: `19, 20, 30, 31`**) | Chu trình thiết kế SLS/Cruise `Table I` (tr. 19 PNG), dữ liệu nổ `100%/107%` + công thức tham số hiệu chỉnh chuẩn `Table II` (tr. 20 PNG), dữ liệu bay mô phỏng `RNI = 0,35–1,17` `Table III` & `Figs. 13–14` (tr. 16–17, 20, 30–31 PNG) chứng minh **phá vỡ tổng quát hóa khi `RNI < 0,50`**; thực đo $\eta_c = 0,738$ (vs `0,83` thiết kế) làm hụt mạnh lực đẩy & tăng `~15,8%` SFC (tr. 11, 20). | Điểm kiểm chuẩn chính xác cho 0D khí thực (sai số `< 1,3%` ở Table I–II trên `JE-180`), nguồn chuẩn cho `EQ-01-04`, `EQ-01-14`, `EQ-01-16`, `GATE-01-07`, `GATE-01-10`. |
| **`#062`** | Song et al. Tsinghua (2024) | `AI / SURROGATE BENCHMARK` | `1–6` | Đánh giá LLM ReAct cho phân tích đường khí Brayton: LLM thuần văn bản tính sai hoàn toàn (Bảng 2 tr. 5); ngay cả khi có tool-calling, cả GPT3.5/GLM4/Llama3-70B đều vấp lỗi khi nối nhiều cụm liên kết chặt mà thiếu trình tự giải & bộ giải tất định (Bảng 4 tr. 6). | Cơ sở khóa cấm LLM tự tính số học nhiệt động/khớp nối 0D trong `ai_optimization_contract`. |
| **`#007`**, **`#060`** | NASA HECC (2017); CFD Forge (2026) | `CFD/FEA + RIG TEST`; `AI BENCHMARK` | `#007: 21, 104`; `#060: 3` | `#007`: 1 tầng nén đo rig đạt `PR_TT = 4,68`, `eta_poly = 85,5%`, nhưng `SM` thực chỉ `7,5%` so với `12%` steady CFD (`-4,5` điểm). `#060` tr. 3: LLM không có cổng tất định duyệt nhầm `12/13` lỗi gài sẵn. | `#007` khóa `GATE-01-09 (SM_0D >= 15%)` và biên `PR_c`; `#060` khóa tuyệt đối quyền duyệt Gate thuộc Deterministic Solver. |

### 2.2. Hệ Phương trình Cốt lõi (`EQ-01-01` → `EQ-01-20`)

1. **Khí quyển ISA 1975 mở rộng Hot-Day / Cold-Day & sàn lạnh bình lưu (`EQ-01-01`):**
   $$T_0 = \max\!\big(190,0,\; T_{\text{ISA}}(h) + \Delta T_{\text{ISA}}\big), \qquad P_0 = \begin{cases} P_{\text{std}}\left(\frac{T_{\text{ISA}}(h)}{T_{\text{std}}}\right)^{\frac{g_0}{R_{\text{air}} L}}, & h \le 11.000\text{ m} \\ P_{11}\exp\!\left(-\frac{g_0 (h - 11.000)}{R_{\text{air}} T_{11}}\right), & 11.000 < h \le 20.000\text{ m} \end{cases}$$
   *(với $L = 0,0065\text{ K/m}$, $T_{\text{std}} = 288,15\text{ K}$, $P_{\text{std}} = 101.325\text{ Pa}$; sàn $190,0\text{ K}$ theo MIL-STD-210C ngăn sụp nhiệt độ tầng bình lưu phi vật lý khi kết hợp $h = 15\text{ km}$ với $\Delta T_{\text{ISA}} = -40\text{ K}$).*

2. **Nhiệt động khí thực NASA Glenn 7 hệ số đa nhiên liệu & nhánh bảo vệ lạnh `< 200 K` (`EQ-01-02`):**
   Thay thế hoàn toàn giả thiết $\gamma = \text{const}$: mỗi cấu tử $i \in \{\text{N}_2, \text{O}_2, \text{Ar}, \text{CO}_2, \text{H}_2\text{O}\}$ tính giải tích $c_{p,i}(T)/R_u$, $h_i(T)/(R_u T)$, $s_i^\circ(T)/R_u$ trên miền $200\text{–}3.200\text{ K}$ (tách đoạn tại $T_{\text{mid}} = 1.000\text{ K}$), nối liên tục $C^1$ không khí khô đóng băng nhiệt dung ($c_p(T) = c_p(200\text{ K})$) trên đoạn $190\text{–}200\text{ K}$ để nghịch đảo Newton–Raphson (`T_from_h`, `T_isentropic`) tuyệt đối không phân kỳ ở góc biên Cold-Day độ cao lớn, trộn theo phân mol sản phẩm cháy nghèo $\text{C}_x\text{H}_y$ (`fuel_type`) tới sai số $< 10^{-9}\text{ K}$.

3. **Cửa hút & Chỉ số Reynolds `RNI` (`EQ-01-03`, `EQ-01-04`):**
   $$h(T_{t2}, 0) = h(T_0, 0) + \tfrac{1}{2}V_0^2, \qquad P_{t2} = \pi_d P_0 \exp\!\left(\frac{s^\circ(T_{t2}, 0) - s^\circ(T_0, 0)}{R_{\text{air}}}\right)$$
   $$\text{RNI} = \frac{\delta_2}{\varphi_2 \sqrt{\theta_2}}, \qquad \delta_2 = \frac{P_{t2}}{101.325}, \quad \theta_2 = \frac{T_{t2}}{288,15}, \quad \varphi_2 = \frac{\mu_{\text{Suth}}(T_{t2})}{\mu_{\text{Suth}}(288,15)}$$
   *(Xác minh trực tiếp NASA `#040` Table III tr. 20 PNG).*

4. **Máy nén Khí thực & Tách bạch Hiệu suất Đoạn nhiệt vs Biểu kiến CHT (`EQ-01-05`, `EQ-01-06`):**
   - Quá trình đẳng entropy chính xác: $s^\circ(T_{t3s}, 0) - s^\circ(T_{t2}, 0) = R_{\text{air}} \ln(PR_c)$.
   - Khi `cht_coupling_enabled = false`: $Q_{\text{ht},c} = 0$, $W_{\text{reheat,cht}} = 0$, $h_{t3} = h_{t2} + (h_{t3s} - h_{t2})/\eta_{c,\text{is}}$.
   - Khi `cht_coupling_enabled = true` (bắt buộc khuyến nghị khi $F_{\text{SLS}} < 300\text{ N}$): chia máy nén thành $\ge 3$ nút liên tiếp thỏa $\text{Bi} < 0,1$ (`#088` tr. 2), truyền dòng nhiệt $Q_{\text{ht},c}$ vào từng nút để tính đúng công nén tăng thêm do hiệu ứng gia nhiệt sớm (*reheat penalty*, `#085` tr. 8 Fig. 12 PNG; `#088` tr. 2–3):
     $$h_{t3} = h_{t2} + \frac{W_c + Q_{\text{ht},c}}{\dot{m}_a}, \qquad \eta_{c,\text{app}} = \frac{h_{t3s} - h_{t2}}{h_{t3} - h_{t2}} < \eta_{c,\text{is}}$$
   - Điều này ngăn chặn lỗi gán nhầm phần suy giảm $\Delta\eta$ do truyền nhiệt nội bộ thành lỗi khí động cánh nén (`#087` tr. 6 Table 3 PNG).

5. **Tách khí trích thứ cấp & Buồng đốt Khí thực (`EQ-01-07`, `EQ-01-08`):**
   $$\dot{m}_{\text{bleed}} = b_{\text{sec}} \dot{m}_a, \qquad \dot{m}_{a,\text{comb}} = \dot{m}_a - \dot{m}_{\text{bleed}}, \qquad P_{t4} = P_{t3}(1 - \Delta P_{b,\text{frac}})$$
   $$h_{\text{air}}(T_{t3}) + f_{\text{comb}} \cdot \text{LHV} \cdot \eta_b (1 - q_{\text{loss,comb}}) = (1 + f_{\text{comb}}) \, h_{\text{gas}}(T_{t4}, f_{\text{comb}})$$
   **Đẳng thức chuyển đổi chính xác giữa chế độ 0D thuần (`JE-180`) và CHT 1D (`#088` PT 2 tr. 3 PNG):**
   $$q_{\text{loss,comb}} \equiv \frac{Q_{\text{ht,comb}}}{\eta_b \, \dot{m}_{f,\text{comb}} \, \text{LHV}} \iff \eta_{b,\text{eff}} = \eta_b (1 - q_{\text{loss,comb}}) = \eta_b - \frac{Q_{\text{ht,comb}}}{\dot{m}_{f,\text{comb}} \, \text{LHV}}$$
   *(triệt tiêu hoàn toàn sai số $(1-\eta_b)$ khi chuyển qua lại giữa hai biểu diễn; $\eta_b$ nằm **tuyệt đối trên tử số**, bác bỏ hoàn toàn `#002` PT 8).* Ở chế độ off-design, hỗ trợ tùy chọn tỷ lệ khí trích theo chênh áp lỗ tiết lưu $\dot{m}_{\text{bleed}}(N) \propto \sqrt{\rho_3 (P_{t3} - P_{\text{sink}})}$ để triệt tiêu độ lệch `~3%` nhiên liệu tại không tải (`#089` tr. 15–16 Fig. 23 PNG).

6. **Cân bằng Công Trục Chính xác, Tuốc-bin Khí thực Có CHT & Định nghĩa EGT (`EQ-01-09`, `EQ-01-10`):**
   $$W_t \cdot \eta_m = W_c + P_{\text{elec}} \qquad (\text{tuyệt đối KHÔNG dùng } W_t = W_c/\text{BWR} \text{ của \#002})$$
   $$h_{t5} = h_{t4} - \frac{W_t - Q_{\text{ht},t}}{\dot{m}_t} \quad (Q_{\text{ht},t} \le 0), \qquad h_{t5s} = h_{t4} - \frac{(W_t + W_{\text{cool,pen,cht}}) / \dot{m}_t}{\eta_{t,\text{is}}}, \qquad P_{t5} = P_{t4}\exp\!\left(\frac{s^\circ(T_{t5s}, f) - s^\circ(T_{t4}, f)}{R_{\text{gas}}}\right)$$
   $$\eta_{t,\text{diab}} = \frac{W_t}{\dot{m}_t (h_{t4} - h_{t5s})} \le \eta_{t,\text{is}}, \qquad \text{EGT} \equiv T_{t5} \text{ (nhiệt độ tổng trung bình theo lưu lượng khối sau tuốc-bin)}$$
   *(Khi `cht_coupling_enabled = false`: $Q_{\text{ht},t} = 0, W_{\text{cool,pen,cht}} = 0, \eta_{t,\text{diab}} = \eta_{t,\text{is}}$. Khi `true`: chia tuốc-bin thành $\ge 3$ nút liên tiếp thỏa $\text{Bi} < 0,1$ theo `#088` tr. 2–4 để tính đúng tổn thất áp suất do làm nguội khí nóng trước/trong khi giãn nở $W_{\text{cool,pen,cht}} \ge 0$, phản ánh chính xác việc tăng $PR_t$, giảm $P_{t5}$ và hạ $\eta_{t,\text{diab}}$ từ `80% → 78,6% → 75%` trong `#088` Hình 2 & 5 tr. 3–4 PNG.)*

7. **Vòi phụt Hội tụ Cố định (`EQ-01-11`), Lực đẩy & Hiệu suất nhiệt (`EQ-01-12`), Hạch toán Kép TSFC (`EQ-01-13`) & Hiệu chỉnh NASA (`EQ-01-14`):**
   - **`EQ-01-11` (Vòi phụt):** Giải phương trình tới hạn khí thực $h(T_{t5,\text{noz}}) - h(T^*) = \tfrac{1}{2}\gamma(T^*) R_{\text{noz}} T^*$ cùng $\eta_n$ để tìm $\text{NPR}_{\text{crit}}$. Nếu $\text{NPR} = P_{t5}/P_0 \ge \text{NPR}_{\text{crit}}$ → `choked` ($M_9=1, P_9 = P_{\text{crit}} > P_0$); ngược lại → `unchoked` ($P_9 = P_0$).
   - **`EQ-01-12` (Lực đẩy & Hiệu suất nhiệt):** $F_{\text{net}} = C_{fg}\big[\dot{m}_{\text{noz}} V_9 + (P_9 - P_0)A_{9,\text{eff}}\big] - \dot{m}_a V_0$, $F_s = F_{\text{net}}/\dot{m}_a$, $\eta_{\text{th}} = \frac{0,5(\dot{m}_{\text{noz}}V_9^2 - \dot{m}_a V_0^2)}{\dot{m}_{f,\text{comb}}\,\text{LHV}}$ *(khớp quy ước động năng mặt cắt ra của `JE-180`)*.
   - **`EQ-01-13` (Hạch toán kép nhiên liệu & TSFC — khóa theo `#089` tr. 3, 14–16 PNG):**
     $$\dot{m}_{f,\text{tank}} = \dot{m}_{f,\text{comb}}(1 + f_{\text{lube}}), \qquad \text{TSFC}_{\text{comb}} = \frac{3600\,\dot{m}_{f,\text{comb}}}{F_{\text{net}}}, \qquad \text{TSFC}_{\text{tank}} = \frac{3600\,\dot{m}_{f,\text{tank}}}{F_{\text{net}}}$$
   - **`EQ-01-14` (Bộ tham số hiệu chỉnh chuẩn NASA `#040` Table II tr. 20 PNG — thay thế lỗi in `#089` PT 5–6):**
     $$N^* = \frac{N}{\sqrt{\theta_2}}, \quad \dot{m}^* = \frac{\dot{m}\sqrt{\theta_2}}{\delta_2}, \quad F^* = \frac{F}{\delta_2}, \quad W_f^* = \frac{W_f}{\delta_2\sqrt{\theta_2}}, \quad \text{TSFC}^* = \frac{\text{TSFC}}{\sqrt{\theta_2}}$$

8. **Khớp nối Off-Design (`EQ-01-15`), Suy giảm `RNI` (`EQ-01-16`), Biên Surge NASA (`EQ-01-17`), Mạng nhiệt CHT 1D (`EQ-01-18`, `EQ-01-19`) & Quy luật Tỷ lệ (`EQ-01-20`):**
   - **`EQ-01-15` (Hệ dư 2×2 Off-Design):** Khớp đồng thời khả năng thông qua cổ NGV $R_{\text{ngv}} = (\dot{m}_t\sqrt{T_{t4}}/P_{t4} - K_{\text{ngv,avail}})/K_{\text{ngv,des}} = 0$ (có hệ số unchoke dạng elip khi $PR_t < 1,85$) và khả năng thông qua vòi phụt cố định $R_{\text{noz}} = (\dot{m}_{\text{noz,avail}}(A_{9,\text{eff}}) - \dot{m}_{\text{noz}})/\dot{m}_{\text{noz}} = 0$.
   - **`EQ-01-16` (Suy giảm độ cao `RNI < 0,50`, `#040` tr. 16–17, Fig. 14 tr. 31 PNG):**
     $$\text{Với } \text{RNI} < 0,50:\quad \dot{m}_{c,\text{eff}} = \dot{m}_{c,\text{map}}\!\left(\frac{\text{RNI}}{0,50}\right)^{0,08}, \qquad 1 - \eta_{c,\text{eff}} = (1 - \eta_{c,\text{map}})\!\left(\frac{0,50}{\text{RNI}}\right)^{0,16}$$
   - **`EQ-01-17` (Biên Surge 0D theo chuẩn NASA tốc độ hiệu chỉnh không đổi, `#007` tr. 21, 104):**
     $$\text{SM}_{0\text{D}} = \left(\frac{PR_{\text{surge}}/\dot{m}_{c,\text{surge}}}{PR_c/\dot{m}_c} - 1\right)\times 100\%$$
     *(khác rạch ròi với định nghĩa chỉ theo lưu lượng $(\dot{m}_o - \dot{m}_s)/\dot{m}_o$ của nhóm Stellenbosch `#010`)*.
   - **`EQ-01-18`, `EQ-01-19`, `EQ-01-20` (Mạng nhiệt CHT 1D & Quy luật tỷ lệ *cube-square*):**
     $$Q_{\text{ht,imp}} = C_1 D_{2,\text{imp}} + C_2 D_{2,\text{imp}}^2, \qquad G_{\text{shaft}} = \frac{\pi d_{\text{shaft}}^2 k_{\text{shaft}}}{4 L_{\text{shaft}}}, \qquad \text{Nu} = 0,0695\,\text{Pr}^{1/3}\text{Re}^{4/5}$$
     Diện tích trao đổi nhiệt tỷ lệ $\sim D_{2,\text{imp}}^2$ trong khi dẫn nhiệt trục $\sim D_{2,\text{imp}}$ và công nén $\sim \dot{m}_a \sim D_{2,\text{imp}}^2$, nên tỷ số $Q_{\text{ht}}/W_c \sim C_1/D_{2,\text{imp}} + C_2$ tăng vọt khi động cơ thu nhỏ về `20–200 N` (`#085` tr. 2–3, 8; `#087` tr. 5–6; `#088` tr. 4 PNG).

### 2.3. Kiến trúc Bộ giải Cục bộ (`Local 0D Cycle + CHT Solver`)

Để chạy tức thì (`< 50 ms` cho toàn miền bay 40 điểm trên CPU Windows bản địa), module `01_cycle_thermo_cht` được tổ chức theo 4 tầng giải tất định lồng nhau:

1. **Tầng 1 — Thư viện Nhiệt động & Khí quyển (`thermo_core`):** Bảng hệ số NASA-7 mở rộng đa nhiên liệu (`Jet-A/A1, JP-8, JP-10, Diesel, SAF`), nội suy vector hóa hoặc giải Newton cục bộ $< 10^{-9}\text{ K}$ cho `T_from_h`, `T_isentropic`, `sonic_throat_state`, và `isa_atmosphere(alt_m, delta_T_isa_K)`.
2. **Tầng 2 — Bộ giải On-Design & Định cỡ Lưu lượng (`on_design_solver`):**
   - Khung chia đôi thích nghi (*scale-adaptive bisection/Brent*) tìm $\dot{m}_a \in [0,01, 10,0]\text{ kg/s}$ (khắc phục giới hạn cứng `lo = 0,05` của `JE-180` vốn sẽ kẹp động cơ `20 N`!) để đạt $|F_{\text{net}} - F_{\text{SLS,target}}|/F_{\text{SLS,target}} < 10^{-6}$.
   - Khi `cht_coupling_enabled = true`: vòng lặp điểm bất động (*damped fixed-point*, hệ số giảm chấn $\omega = 0,5$) giải song song chu trình 0D ↔ mạng điện trở nhiệt 1D (`3 nút nén + trục + stator có khe cách nhiệt + vỏ buồng đốt + 3 nút tuốc-bin + đối lưu/bức xạ ngoài`, `#088` Fig. 1 tr. 2) cho tới $|\Delta T_{\text{node}}| < 0,1\text{ K}$ và $|\Delta Q_{\text{ht}}|/W_c < 10^{-4}$ (hội tụ trong ~8–15 vòng).
3. **Tầng 3 — Bộ giải Off-Design & Bộ điều tốc FADEC (`off_design_matcher`):**
   - Biến trạng thái ẩn: $\mathbf{x} = [\beta_{\text{comp}}, T_{t4}]^T$ ở chế độ giữ tốc độ cơ $N_{\text{mech}}$ (`N_mech_governed` hoặc `N_corr_limit`); tự động chuyển sang $\mathbf{x} = [\beta_{\text{comp}}, N_c]^T$ tại $T_{t4} = T_{t4,\max}$ khi chạm trần nhiệt (`Tt4_governed`).
   - Phương pháp giải: **2×2 Damped Newton–Raphson** với Jacobian sai phân hữu hạn, kẹp bước cực đại `20%` chiều rộng miền, line-search chia đôi $\alpha \leftarrow 0,5\alpha$, kết hợp **homotopy khởi tạo $T_{t4}$ trong miền vòi thông dòng (`NPR > 1,06`)** để tránh vùng phẳng $P_{t5} \le P_0$ ở không tải `30–50% N`.
   - Sinh tự động ma trận **10 điểm góc biên chuẩn (`CP-1` → `CP-10`)**: kế thừa trọn vẹn `CP-1..CP-8` của `JE-180` và bổ sung **`CP-9: Hot-Day SLS (ISA + 25 K)`** (điều khiển derating lực đẩy & trần nhiệt $T_{t3}/T_{t4}/T_{t5}$) cùng **`CP-10: Cold-Day SL/Cruise (ISA - 30 K)`** (điều khiển cực đại $N_c$, $\dot{m}_a$, $P_{t3}$ và biên surge $SM$).
4. **Tầng 4 — Bản đồ Độ nhạy Cục bộ (*Sensitivity Jacobian Map*):**
   - Tự động tính đạo hàm riêng chuẩn hóa $\frac{\partial (F_{\text{net}}, \text{TSFC}_{\text{tank}}, T_{t3}, T_{t5}, \text{NPR})}{\partial (\eta_{c,\text{is}}, \eta_{t,\text{is}}, q_{\text{loss,comb}}, b_{\text{sec}}, f_{\text{lube}}, \Delta P_b)}$ quanh điểm thiết kế để cấp trực tiếp cho UI Desktop `PySide6` và đầu vào chẩn đoán có cấu trúc cho Cloud LLM Advisor.

---

## 3. Ràng buộc Cứng & Cổng Kiểm chứng Tất định (Deterministic Gates)

Toàn bộ `14` cổng kiểm chứng dưới đây được thực thi 100% bằng mã kiểm toán tất định (khớp [`schemas/01_cycle_thermo_cht.yaml`](schemas/01_cycle_thermo_cht.yaml) và cơ chế ngăn LLM tự duyệt của `#060` tr. 3):

| Mã Gate | Tên kiểm chứng | Biểu thức tất định | Mức độ | Bằng chứng PDF gốc |
|---|---|---|---|---|
| `GATE-01-01` | Bảo toàn công trục đơn | `abs(W_t_W * eta_m - (W_c_W + P_elec_W)) / max(1, W_c_W) < 0.001` | `HARD_BLOCK` | `#040` tr. 19–20; `#089` tr. 1 |
| `GATE-01-02` | Bảo toàn khối lượng toàn trạm | `abs((mdot_comb_air + mdot_bleed + mdot_f) - (mdot_air + mdot_f)) / mdot_air < 1e-6` | `HARD_BLOCK` | `#040` tr. 19; `#089` tr. 3, 15 |
| `GATE-01-03` | Cân bằng năng lượng buồng đốt & biên cháy nghèo | `rel_err_energy < 1e-6` và `far_combustor < 0.95 * FAR_stoich` | `HARD_BLOCK` | `#088` tr. 3 PNG; `#040` tr. 19 |
| `GATE-01-04` | Đạt lực đẩy mục tiêu SLS | `abs(F_net_N - F_sls_target_N) / F_sls_target_N < 0.005` | `HARD_BLOCK` | `#086` tr. 3–4; `JE-180` |
| `GATE-01-05` | Trần nhiệt EGT tổng (danh định vs quá tốc `107%`) & chống nhầm `T9` tĩnh | `(Tt5_K <= 1123.15 if N_mech_pct <= 100 else <= 1223.15)` **và** `Tt5_K > T9_K + 0.45*V9_m_s^2/1300` **và** `(choked => Tt5_K - T9_K >= 50 K)` | `HARD_BLOCK` | `#001` tr. 5; `#040` tr. 20; `#089` tr. 13–14 |
| `GATE-01-06` | Trần TIT tuốc-bin kim loại không làm mát (danh định vs quá tốc `107%`) | `Tt4_K <= 1273.15` (`1.000 °C` tại `N <= 100%`; `<= 1.400 K` tại `CP-8` quá tốc ngắn hạn `107%`) | `HARD_BLOCK` | `#039` tr. 2, 21; `#040` tr. 5, 20; `#088` tr. 3 |
| `GATE-01-07` | Độ bền suy giảm hiệu suất nén `-4` điểm % (tách On-Design vs `CP-2` Off-Design) | On-design cố định $(\dot{m}_a, PR_c)$: `F_net >= (0.935 if PR_c >= 3.5 else 0.850) * F_sls_target_N`; Off-design khớp `CP-2`: `F_net_CP2 >= (0.800 if PR_c >= 3.5 else 0.500) * F_sls_target_N` | `HARD_BLOCK` | `#040` tr. 11–12, 16, 20 PNG |
| `GATE-01-08` | Hội tụ 100% toàn miền bay & `CP-1..CP-10` | `converged_points == total_points` và `max_residual_norm < 1e-4` | `HARD_BLOCK` | `#040` tr. 13, 20; `JE-180` |
| `GATE-01-09` | Biên surge 0D tối thiểu toàn miền bay | `min(SM_0D_pct) >= 15.0` (bù độ lệch `-4,5` điểm steady CFD→rig `#007`) | `HARD_BLOCK` | `#007` tr. 21, 104 Table 5 |
| `GATE-01-10` | Kích hoạt suy giảm Reynolds độ cao | Mọi điểm có `rni_inlet < rni_threshold (0.50)` bắt buộc bật `rni_penalty_applied == true` | `HARD_BLOCK` | `#040` tr. 16–17, 30–31 PNG |
| `GATE-01-11` | Nhất quán hạch toán kép TSFC buồng đốt vs bình chứa | `tsfc_total_tank >= tsfc_comb` và `abs(tsfc_total_tank/tsfc_comb - (1+bearing_lube_fuel_frac)) < 1e-4` | `HARD_BLOCK` | `#089` tr. 3, 14–16 PNG |
| `GATE-01-12` | Ngưỡng nhiệt vật liệu bánh nén (Al vs Ti-6Al-4V) | `max_corner(Tt3_K) <= 473.15` (`200 °C`); vượt ngưỡng → bắt buộc Ti-6Al-4V | `WARNING` | `#007` tr. 21; `JE-180` D1 |
| `GATE-01-13` | Khuyến nghị bật mạng nhiệt CHT dải vi mô | `F_sls_target_N >= 300.0` hoặc `cht_coupling_enabled == true` | `WARNING` | `#087` tr. 5–6; `#088` tr. 4 PNG |
| `GATE-01-14` | Cảnh báo tiền tắt lửa nghèo không tải & lệch đo EGT | `far_combustor_idle >= 0.014` (nối Đợt 3) + cờ cảnh báo EGT 1 điểm | `WARNING` | `#089` tr. 13–15; `#090` tr. 8 |

---

## 4. Ma trận Khớp nối Liên phân hệ (Coupling Graph)

### 4.1. Luồng Dữ liệu Khóa cứng với Đợt `02`–`08`

| Phân hệ đối tác | `01_cycle_thermo_cht` **XUẤT SANG** (Downstream) | `01_cycle_thermo_cht` **NHẬN LẠI** (Upstream / Feedback) | Mã vòng lặp & Tiêu chuẩn hội tụ |
|---|---|---|---|
| **`02_compressor_diffuser`** | `F_sls_target_N`, `OD_max_m`, `alt_m`, `M0`, `delta_T_isa_K`, `Tt2_K`, `Pt2_Pa`, `rni_inlet`, `rni_threshold`, `mdot_air_kg_s`, `PR_c`, `Tt3_K`, `Pt3_Pa`, `Q_ht_comp_W`, `eta_c_diabatic_app` | `eta_c_is`, `D2_imp_m`, bản đồ máy nén 1D/CFD (`PR_c(Nc, beta)`, `mdot_c(Nc, beta)`, đường surge), cập nhật `SM_0D_pct` | **`L1`**: `abs(delta_eta_c_is) < 0.002` và `abs(delta_PR_c_rel) < 0.005` |
| **`03_combustor_injection`** | `OD_max_m`, `alt_m`, `mdot_air_kg_s`, `PR_c`, `Tt3_K`, `Pt3_Pa`, `Tt4_K`, `Pt4_Pa`, `far_combustor`, `mdot_fuel_comb_kg_s`, `fuel_lhv_J_kg`, `fuel_type`, `combustor_heat_loss_frac`, `Q_ht_comb_W` | `combustor_dp_frac`, `eta_b`, cập nhật tổn thất nhiệt buồng đốt thực (`Q_ht_comb_W`) | **`L2`**: `abs(delta_combustor_dp_frac) < 0.002` và `abs(delta_eta_b) < 0.002` |
| **`04_turbine_hot_section`** | `F_sls_target_N`, `mdot_air_kg_s`, `Tt4_K`, `Pt4_Pa`, `W_c_W`, `W_t_W`, `PR_t`, `Tt5_K`, `Pt5_Pa`, `ngv_flow_capacity_SI`, `Q_ht_turb_W`, `eta_t_diabatic_app`, `combustor_heat_loss_frac` | `eta_t_is`, `A4_ngv_throat_m2`, đường thông qua NGV thực (choked/unchoked) | **`L3`**: `abs(delta_eta_t_is) < 0.002` và `abs(delta_A4_ngv_throat_m2_rel) < 0.005` |
| **`05_fea_rotordynamics`** | `OD_max_m`, `mdot_air_kg_s`, `PR_c`, `Tt3_K`, `Pt3_Pa`, `Tt4_K`, `W_c_W`, `W_t_W`, `P_elec_W`, `mdot_fuel_comb_kg_s`, `Q_ht_comb_W` (tải nhiệt & áp suất 10 góc biên `CP-1..CP-10`) | `secondary_air_bleed_frac`, `bearing_lube_fuel_frac`, `eta_m`, `stator_thermal_break_m`, công suất nhiệt CHT 3D/1D (`Q_ht_comp_W`, `Q_ht_turb_W`, `Q_ht_comb_W`, `combustor_heat_loss_frac`) | **`L4`**: `abs(delta_secondary_air_bleed_frac) < 0.001` và `abs(delta_Q_ht_comp_W)/W_c_W < 0.002` |
| **`06_inlet_nozzle_control`** | `F_sls_target_N`, `alt_m`, `M0`, `delta_T_isa_K`, `T0_K`, `P0_Pa`, `Tt2_K`, `Pt2_Pa`, `mdot_air_kg_s`, `PR_c`, `Pt3_Pa`, `Tt4_K`, `Pt4_Pa`, `far_combustor`, `mdot_fuel_comb_kg_s`, `mdot_fuel_total_tank_kg_s`, `PR_t`, `ngv_flow_capacity_SI`, `Tt5_K`, `Pt5_Pa`, `NPR`, `T9_K`, `V9_m_s`, `A9_geom_m2`, `F_net_N`, `SM_0D_pct`, `P_elec_W` | `pi_inlet`, `nozzle_eff`, `nozzle_discharge_coeff`, giới hạn điều tốc FADEC | **`L5`**: `abs(delta_pi_inlet) < 0.002` và `abs(delta_nozzle_eff) < 0.002` |
| **`07_dfam_mfg_qa`** | `OD_max_m`, `Tt3_K`, `A9_geom_m2` | Biến đổi diện tích cổ thực tế sau in/CNC & phạt nhám bề mặt qua Đợt `02`/`04` | Liên kết 1 chiều + phản hồi qua `L1`/`L3` |
| **`08_software_arch_llm_mdo`** | `F_sls_target_N`, `F_net_N`, `specific_thrust_N_s_kg`, `tsfc_comb_kg_N_h`, `tsfc_total_tank_kg_N_h`, `mdot_fuel_total_tank_kg_s`, `eta_th`, `eta_c_diabatic_app`, Gate report `GATE-01-01..14`, Sensitivity Jacobian | Vector quyết định liên tục (`PR_c`, `Tt4_K`, `mdot_air_kg_s`, `A9_geom_m2`) và chuyển mạch kiến trúc rời rạc sau duyệt kỹ sư | Vòng MDO cục bộ bán tự động tối đa `N` vòng |

### 4.2. Thứ tự Hội tụ Đa phân hệ Khuyến nghị

```text
[Spec Input: F_sls_target_N, OD_max_m, alt_m, M0, delta_T_isa_K, fuel_type]
       │
       ▼
  (Inner 0D Cycle + 1D CHT Fixed-Point) ──► On-Design Station Bus (0-2-3-4-5-9)
       │                                          │
       │◄─── Loop L1 (02: eta_c_is, Map) ◄────────┤
       │◄─── Loop L2 (03: dp_b, eta_b)   ◄────────┤──► Off-Design 2x2 Newton (CP-1..CP-10)
       │◄─── Loop L3 (04: eta_t_is, A4)  ◄────────┤          │
       │◄─── Loop L4 (05: bleed, lube, CHT) ◄─────┤          ▼
       │◄─── Loop L5 (06: pi_inlet, eta_n) ◄──────┘   Deterministic Gates (GATE-01-01..14)
```

---

## 5. Lỗ hổng Dữ liệu (`DATA_GAP_P0`), Ranh giới Ngoại suy & Bẫy lỗi cần chặn

### 5.1. Lỗ hổng Dữ liệu Ưu tiên P0 (`data_gaps_p0`)

| Mã Gap | Mô tả chính xác hiện trạng kho cục bộ | Thông số chịu ảnh hưởng | Chính sách dự phòng bắt buộc trong phần mềm |
|---|---|---|---|
| **`GAP-P0-OEM12`** | Thư mục `papers/12_oem_datasheets_benchmarks/` hiện có **`0 PDF`** (chỉ có `README.md`): thiếu toàn bộ datasheet gốc của **Kratos TDI-J85**, **PBS TJ100**, **PBS TJ80-120**, **P&W TJ150** và hồ sơ chứng chỉ dân dụng **`EASA.E.098`**. | `tsfc_total_tank_kg_N_h`, `tsfc_comb_kg_N_h`, `OD_max_m`, `F_sls_target_N` | Mọi điểm benchmark OEM thương mại bắt buộc gắn nhãn tường minh **`[External OEM] / DATA_GAP_P0`**; tuyệt đối không tự bịa số OEM hoặc đưa vào cổng `HARD_BLOCK` cho đến khi Brand nạp PDF gốc vào `papers/00_inbox/` qua quy trình `Cập nhật kho`. |
| **`GAP-P0-RNI-MICRO-ALT`** | Kho chưa có bộ dữ liệu chạy nổ buồng độ cao đo trực tiếp suy giảm `RNI < 0,50` cho động cơ ly tâm/dòng hỗn hợp cỡ `20–800 N` (`#040` là động cơ hướng trục 4 tầng `2.669 N`; `#089` KARI AETF mới mô phỏng áp suất `0–3 km` chưa quét sâu vùng `RNI < 0,50`). | `rni_threshold`, `eta_c_is`, `mdot_air_kg_s`, `D2_imp_m` | Dùng mốc NASA `#040` (`RNI < 0,50`, số mũ Wassell `0,08 / 0,16`) làm mặc định, gắn dải bất định `±2 điểm % eta_c` khi `D2_imp_m < 0,10 m` & `alt_m > 5.000 m`, và hiệu chỉnh lại bằng CFD 3D ở Đợt 2. |

### 5.2. Ranh giới Ngoại suy & Bẫy lỗi Kiểm dịch Bắt buộc (`pitfalls_and_exclusions`)

1. **Đính chính gán nhãn tài liệu trong kho (`#085` vs `#087`):** Xác minh trực tiếp trên PDF gốc khẳng định **`#085` là bài Epstein (2004)** (*Millimeter-Scale MEMS Gas Turbine Engines*, MIT) — chính là tệp mang lỗi font Symbol `µm → mm` (sai lệch 1.000× trên tr. 5, 8, 12 đã xác minh bằng ảnh PNG) — còn **Verstraete (2007)** là **`#087`** (*Numerical Study of the Heat Transfer in Micro Gas Turbines*, VKI) và **Verstraete & Bowkett (2015)** là **`#088`**. Phần mềm & bộ RAG tuyệt đối giữ đúng ánh xạ `#085 = Epstein (2004)`, `#087 = Verstraete (2007)`, `#088 = Verstraete & Bowkett (2015)`.
2. **Kiểm dịch `#002` (Aksoy & Son 2026) — `PROHIBITED_EQUATIONS`:** Đã xác minh nguyên văn trên PDF tr. 4–7:
   - **PT (8) tr. 4:** $T_{04} = T_{03} + \frac{\dot{m}_f \text{LHV}}{\dot{m}_{\text{total}} c_p(T_{03}) \eta_b}$ → đặt $\eta_b$ ở **mẫu số** (hiệu suất cháy thấp lại làm tăng $T_{04}$!) và lấy $c_p$ tại $T_{03}$.
   - **PT (12) tr. 5 & Hình 4 tr. 7:** $W_t = W_c / \text{BWR}$ với `BWR = 0,81 → 0,67` → nhầm công thức chu trình tuốc-bin phát điện, phá vỡ bảo toàn công trục `23–49%`.
   - **PT (27) tr. 6:** $\text{EGT} = T_5$ (nhiệt độ **tĩnh** miệng ra vòi phụt) → thấp hơn $T_{t5}$ thực ~144 K.
   - **Mục 2.2 tr. 5:** tỷ lệ $\dot{m}_a$ theo $\rho_0/\rho_{\text{sea}}$ giữ hằng FAR không khớp bản đồ thành phần.
   → **Cấm 100%** sinh mã từ công thức `#002`.
3. **Phát hiện lỗi in công thức trong `#089` (tr. 12–13 PNG) và `#087` (tr. 4 PNG):**
   - Trong `#089` (Lee KARI 2024), ảnh PNG tr. 12–13 xác nhận bản in viết nhầm PT (5) $W_f^* = W_f \sqrt{\delta}/\theta$ và PT (6) $\text{TSFC}^* = \text{TSFC}/\theta$. Phần mềm **bắt buộc dùng công thức chuẩn NASA `#040` Table II tr. 20 PNG**: $W_f^* = W_f/(\delta_2\sqrt{\theta_2})$ và $\text{TSFC}^* = \text{TSFC}/\sqrt{\theta_2}$.
   - Trong `#087` (Verstraete 2007), văn bản tr. 4 gọi nhầm độ dẫn trục (`W/K`) là "thermal resistance" và viết $(\pi d^2 \lambda)/l$ (thiếu hệ số `/4`), nhưng giá trị số tác giả tính ra `0,079 W/K` (cho $d=6\text{ mm}, l=10\text{ mm}, \lambda=28\text{ W/(m·K)}$) khớp chính xác $\frac{\pi (0,006)^2 \cdot 28}{4 \cdot 0,010} = 0,07917\text{ W/K}$. Ngoài ra trên tr. 6 PNG, trường hợp vỏ shroud đoạn nhiệt giảm hiệu suất đa biến **3,9 điểm %** so với đoạn nhiệt (`75,1% → 71,2%`, tức `-3,2` điểm so với vỏ đẳng nhiệt `74,4%`). Phần mềm dùng công thức đúng `EQ-01-18`.
   - Trong `#040` Table I tr. 19 PNG, tiêu đề cột SFC in lỗi đơn vị `(kg/lb)/N ((lb/hr)/lb)` trong khi con số `1,114` và `1,300` chính xác theo đơn vị `lbm/(lbf*h)` (`= 0,1136` và `0,1326 kg/(N*h)`).
4. **Cấm tuyệt đối `#032` và `#099`:** `#032` (đã xác minh tr. 1 là luận văn *English Language Teaching*, METU 2009) cấm 100% khỏi RAG/bằng chứng; `#099` (đã xác minh tr. 12 mâu thuẫn nội tại `D = 2,6 mm` trong miền `8–12 mm`, tỷ số diện tích `0,11` vs `0,757`) cấm dùng định cỡ.
5. **Ranh giới ngoại suy quy mô & cấu hình:** Không ngoại suy trực tiếp máy nén hướng trục 4 tầng GE J85 / NASA `2.669 N` (`#039/#040`), hay MEMS silicon `10–100 W` (`#085`), hay JetCat P80/P300 `90–300 N` (`#004/#089`) sang dải lực đẩy khác mà không hiệu chỉnh số Reynolds theo dây cung, tổn thất nhiệt tỷ đối $Q/P$, và mạch bôi trơn/trích khí.

---

## 6. Phân vai Numerical Optimizer vs Cloud LLM Advisor & Đối chứng Golden Benchmark `JE-180`

### 6.1. Hợp đồng Phân vai AI (`ai_optimization_contract`)

Cơ sở thực nghiệm trực tiếp từ **`#062`** (tr. 5–6 Bảng 2–4: LLM thuần văn bản thất bại trên tính toán nhiệt động cơ bản và dễ gãy chuỗi trên hệ ghép nối nhiều cụm) và **`#060`** (tr. 3: LLM không có cổng tất định duyệt nhầm `12/13` lỗi gài sẵn):

| Vai trò trong kiến trúc Desktop App | Công cụ thực thi | Biến / Hành động được cấp quyền | Ràng buộc cấm tuyệt đối |
|---|---|---|---|
| **1. Deterministic 0D+CHT Solver & Gate Engine** | Python cục bộ (`thermo_core`, `on_design`, `off_design`, `cht_1d`, `gate_eval`) | Tính toàn bộ trạng thái khí thực, hội tụ Newton 2×2, mạng CHT 1D, sinh Jacobian độ nhạy, và **ra phán quyết duy nhất `PASS/FAIL`** cho `GATE-01-01..14`. | Không phụ thuộc mạng hay LLM. |
| **2. Numerical Optimizer (Biến liên tục)** | SciPy SLSQP / NSGA-II / MOGWO cục bộ (tham chiếu `#004` tr. 4, 14) | Tối ưu đa mục tiêu (`min TSFC_tank`, `max F_s`, `max SM_0D`) trên 4 biến liên tục: **`PR_c`, `Tt4_K`, `mdot_air_kg_s`, `A9_geom_m2`** trong biên hợp lệ, chịu kẹp cứng bởi `GATE-01-01..11`. | Không tự đổi cấu trúc vật liệu hay topology rời rạc. |
| **3. Cloud LLM Advisor + Local RAG (118 PDF)** | Cloud LLM API (Gemini / OpenAI) + truy vấn cục bộ `fulltext.sqlite` & `bang-chung.md` (chặn cứng `#032`, `#002`, `#099`) | Đọc báo cáo trượt Gate & Sensitivity Jacobian để **chẩn đoán nút thắt vật lý và đề xuất chuyển mạch kiến trúc rời rạc** (chờ kỹ sư duyệt):<br>1. `max(Tt3_K) > 473,15 K` → Đổi bánh nén Al 2618 → Ti-6Al-4V hoặc chia Block 1/2 (`#007, #040`).<br>2. `Tt4_K > 1.000 K` → Cấm thép/IN718 trên rotor, chuyển IN713C/MAR-M247/ABD-900AM (`#086, #039, #040`).<br>3. `F_sls < 300 N` & tắt CHT → Bật mạng CHT 1D + khe cách nhiệt stator `>= 2 mm` (`#087, #088, #085`).<br>4. `F_sls > 450 N` & `f_lube > 5%` → Đề xuất hạ trích bôi trơn về `2–3%` hoặc bầu dầu kín (`#001, #089`).<br>5. `PR_c > 4,6` & `SM_0D < 15%` → Hạ `PR_c = 4,2–4,4` hoặc chuyển mixed-flow / `1A+1R` (`#001, #007`).<br>6. `FAR_idle < 0,014` → Kích hoạt rà LBO Đợt 3 & yêu cầu vòng đo EGT `>= 3–4` điểm (`#089, #090`). | **Cấm 100%:** tự duyệt `PASS/FAIL` bất kỳ Gate nào; tự tính số học $c_p(T), h(T)$, matching 0D bằng văn bản; gọi công thức cấm `#002` hay lỗi in `#089`; bịa số OEM `GAP-P0-OEM12`. |

### 6.2. Đối chứng Toàn diện với Golden Benchmark `JE-180` (`800 N SLS`)

Kiểm toán chéo trực tiếp trên [`cycle/design_point.json`](../../cycle/design_point.json), [`cycle/corner_loads.json`](../../cycle/corner_loads.json), [`cycle/validation_report.json`](../../cycle/validation_report.json) và [`cycle/gate_g1_report.json`](../../cycle/gate_g1_report.json):

| Hạng mục đối chứng `JE-180` | Giá trị Golden (`cycle/*.json`) | Khớp đặc tả Đợt 1 (`01_cycle_thermo_cht`) | Ghi chú sai lệch / Đánh giá kiểm toán |
|---|---|---|---|
| **Điểm thiết kế SLS (`CP-1`)** | `F = 800,0 N`, `mdot_a = 1,348827 kg/s`, `PR_c = 4,50`, `Tt3 = 484,593 K (211,44 °C)`, `Pt3 = 451.402,88 Pa`, `Tt4 = 1.200,0 K`, `Pt4 = 428.832,73 Pa`, `Tt5 = 1.029,91 K (756,76 °C)`, `Pt5 = 197.985,25 Pa`, `T9 = 885,47 K (612,32 °C)`, `NPR = 1,95396` (choked), `A9_geom = 0,005716 m²` | **KHỚP 100%** mọi tên biến chuẩn, đơn vị SI và phương trình khí thực NASA-7 | *Lưu ý nhỏ làm tròn bảng hợp đồng:* `00_SCHEMA_CONTRACT.md` ghi tròn `Tt3 = 484,55 K` và `Pt5 = 197.977 Pa` (chênh `0,009%` / `0,004%` so với bản chạy mới nhất trong `design_point.json`: `484,593 K` và `197.985,25 Pa`). YAML Đợt 1 khóa theo số chính xác từ `design_point.json`. |
| **Bảo toàn năng lượng & khối lượng** | `shaft_balance_rel_err = 0,0`, `mass_balance_rel_err = 0,0` | **PASS `GATE-01-01` & `GATE-01-02`** | Không dính bất kỳ lỗi nào trong 3 lỗi của `#002`. |
| **Hạch toán kép nhiên liệu/bôi trơn (`#089`)** | `mdot_fuel_comb = 0,027545 kg/s` → `tsfc_comb = 0,123953 kg/(N·h)`; với `bearing_lube_fuel_frac = 0,030`: `mdot_tank = 0,028371 kg/s` → `tsfc_total_tank = 0,127672 kg/(N·h)` (`+3,0%`, vẫn `<= 0,132`); nếu lấy kiểu JetCat `1/13 (8,33%)` → `0,134283` (vượt trần `0,132`). | **PASS `GATE-01-11`** | `on_design.py` đã có `fuel_oil_lubrication_tsfc_budget_089`, nhưng `off_design.py` **chưa truyền `bearing_lube_fuel_frac`** vào các điểm off-design — đây là hạng mục bắt buộc nâng cấp ở phần mềm tổng quát. |
| **Độ nhạy suy giảm nén (`#040`)** | On-design cố định `mdot_air/PR_c` tại `eta_c = 0,74` (`-4` điểm): `F_net = 769,612 N` (`96,2% >= 93,5%`), `TSFC = 0,127093`, `NPR = 1,8657` (unchoked). Off-design khớp `CP-2` (`Tt4_governed = 1.200 K`): `F_net = 716,668 N` (`89,6% >= 80,0%`). | **PASS `GATE-01-07`** | Xác nhận cả hai vế của `GATE-01-07` trước rủi ro suy giảm máy nén thực tế như `#040` tr. 11–12. |
| **Đối chứng thực nghiệm `validation_report.json`** | NASA `#040` Table I SLS: `F +0,16%`, `SFC +0,48%`; Cruise 6 km M=0,8: `F -1,25%`, `SFC +1,92%`; Table II Hot-Fire `100%/107%`: `F -0,55%/-0,90%`, `TSFC +0,56%/+0,91%`; JetCat P80 `#004`: `F +2,67%`, `TSFC -2,60%`. | **4/4 bộ chuẩn `< ±3%`** | Chứng minh lõi nhiệt động 0D khí thực vận hành chuẩn xác không cần tinh chỉnh ép (*zero-tuning*) từ `92 N` tới `3.120 N`. |
| **Miền bay Off-Design (`CP-1..CP-8`)** | Hội tụ `37/37 (100%)`, `min SM_0D = 16,95% >= 15%`, `CP-4 SL M=0,8` có `Tt3 = 251,87 °C` (100% N) / `247,52 °C` (FADEC 1.200 K) → khóa Ti-6Al-4V; `CP-7 Idle 50%` unchoked (`NPR = 1,118`, `FAR = 0,01559`); `CP-8` quá tốc `107%` đạt `Tt4 = 1.339,56 K <= 1.400 K` & `Tt5 = 1.155,05 K <= 1.223,15 K`; `4` điểm độ cao kích hoạt `RNI < 0,50` (`min RNI = 0,397`). | **PASS `GATE-01-05, 06, 08, 09, 10`, `12` (cảnh báo Ti-6Al-4V)** | Toàn bộ 14/14 tiêu chí của `gate_g1_report.json` (`G1.1` + `G1.2`) đạt `PASS`. |

### 6.3. Danh mục 6 Nâng cấp Phần mềm từ `JE-180` (`800 N`) lên Nền tảng Tổng quát `20–2.000 N`

1. **Khung chia đôi lưu lượng thích nghi (`[0,01, 10,0] kg/s`):** Loại bỏ cận dưới cứng `lo = 0,05 kg/s` trong `cycle/on_design.py:373` để giải chính xác động cơ siêu nhỏ `20–40 N`.
2. **Mở rộng khí quyển `delta_T_isa_K` (kẹp sàn `T0 >= 190 K` + nhánh bảo vệ `thermo_core < 200 K`) & 2 góc biên mới (`CP-9` Hot-Day `ISA+25 K`, `CP-10` Cold-Day `ISA-30 K`):** Bổ sung vào `thermo.py` & `off_design.py` để bao trọn đỉnh nhiệt `Tt3/Tt4` ngày nóng và đỉnh $N_c / P_{t3}$ / kẹp `SM` ngày lạnh mà không gây lỗi phân kỳ `T_from_h` ở tầng bình lưu lạnh.
3. **Tích hợp Mạng nhiệt Tập trung CHT 1D đối xứng (`cht_1d_network`):** Tự động tính `Q_ht_comp_W`, `Q_ht_comb_W`, `Q_ht_turb_W`, `eta_c_diabatic_app`, `eta_t_diabatic_app` (3 nút/rotor thỏa $\text{Bi} < 0,1$, tính cả phạt áp suất tuốc-bin $W_{\text{cool,pen,cht}}$) và tác động khe cách nhiệt `stator_thermal_break_m` theo `#087/#088` (bắt buộc kích hoạt cảnh báo dưới `300 N`).
4. **Đa nhiên liệu tham số hóa (`fuel_type` → `C_x H_y, LHV`):** Cho phép chuyển đổi mượt `Jet-A/A1`, `JP-8`, `JP-10`, `Diesel`, `SAF` trong `thermo_core` thay vì cố định `C12H23`.
5. **Đồng bộ hóa hạch toán `bearing_lube_fuel_frac` & trích khí theo chênh áp vào Off-Design:** Truyền `bearing_lube_fuel_frac` xuống toàn bộ miền bay (`CP-1..CP-10`) và hỗ trợ mô hình `secondary_air_bleed_frac(N)` phụ thuộc $\Delta P$ theo `#089` tr. 15–16.
6. **Cờ chẩn đoán hiệu chỉnh đo kiểm thực nghiệm (`#089, #090`):** Tích hợp bộ chuyển đổi `0D mass-averaged Tt5` ↔ biên bất định cảm biến EGT (bức xạ, hệ số hồi phục, phân bố hướng kính tới `200 K` ở RPM thấp) và tiêu chuẩn hiệu chỉnh NASA `#040` khi nạp dữ liệu bàn thử.
