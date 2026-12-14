# Đặc tả Hệ thống Điều khiển Số FADEC & Động lực học Quá độ — Động cơ `JE-180` (`spec-fadec-control.md`)

> **Hạng mục:** Phase 5 — Step 5.2 (`docs/spec-fadec-control.md`)  
> **Mã nguồn & Hồ sơ đối chiếu:** [`control/transient_sim.py`](../control/transient_sim.py) · [`control/fadec_schedules.json`](../control/fadec_schedules.json) · [`control/transient_results.json`](../control/transient_results.json) · [`control/transient_traces.csv`](../control/transient_traces.csv)  
> **Mức kiểm chứng:** **`0D/1D_TRANSIENT_ODE` (`PASS_0D_MAP_PRELIMINARY` — 9/9 tiêu chí `G5.2` đạt trên bản đồ máy nén giải tích Phase 1.2 + quán tính 3D CAD $J_{\text{rotor}} = 0,005894\text{ kg·m}^2$; cần chạy lại sau khi thay bản đồ 3D CFD `SU2` từ Step 4.1 theo Loop L1).**  
> **Quy tắc an toàn AI:** **TUYỆT ĐỐI CẤM đưa LLM hoặc mạng nơ-ron không tất định vào vòng điều khiển thời gian thực FADEC!** Toàn bộ luật điều khiển dưới đây chạy bằng mã nhúng tất định 200 Hz (chu kỳ `5 ms`).

---

## 1. Thông số Động lực học Trục & Kiến trúc Phần cứng FADEC

- **Quán tính cụm quay thực từ CAD 3D (Step 3.1 + Step 4.4 sơ bộ):**
  - Tổng khối lượng quay: $m_{\text{rot}} = 4,352\text{ kg}$ (PMG mũi `0,167 kg` + Bánh nén Ti-6Al-4V `1,695 kg` + Trục rỗng `1,078 kg` + Blisk tuốc-bin cổ đặc IN713C `1,180 kg` + vòng trong ổ bi/phụ kiện).
  - Tổng mô-men quán tính cực: **$J_{\text{rotor}} = 0,005894\text{ kg·m}^2$** tại tốc độ định mức $N_{100\%} = 64.274\text{ rpm}$ ($\omega = 6.730,8\text{ rad/s}$).
  - Phương trình động lực học trục ([`#027`](../papers/06_fadec_control_starting_diagnostics/1972_NASA_19720009072_Generalized_simulation_technique_for_turbojet_engine_sy.pdf) tr. 44, [`#031`](../papers/06_fadec_control_starting_diagnostics/2025_Derbel_Turbojet_Performance_Subsonic_Flight_Control_Parameter.pdf) tr. 11):
    $$\frac{d\omega}{dt} = \frac{W_t \eta_m - W_c - P_{\text{PMG,load}} + P_{\text{starter}}}{J_{\text{rotor}} \, \omega}$$
- **Chu kỳ lấy mẫu vòng kín:** **`5,0 ms` (`200 Hz`)** — nhanh gấp 5× mốc `25 ms` của GE J85-13 cỡ lớn ([`#028`](../papers/06_fadec_control_starting_diagnostics/1972_NASA_19720023127_Sea_level_evaluation_of_digitally_implemented_turbojet.pdf) tr. 24, *ranh giới quy mô: động cơ cỡ lớn có quán tính lớn hơn nhiều chục lần*).
- **Bộ cảm biến tối thiểu (Expendable / Attritable Low-Cost Suite — cập nhật bằng chứng `#089, #090`):**
  1. **Tốc độ trục $N$:** Cảm biến từ trở / Hall kép trên rotor PMG mũi (`0–75.000 rpm`, sai số $\le \pm 0,1\%$, dự phòng chéo bằng phản hồi EMF 3 pha của PMG). **Bắt buộc bọc giáp chống nhiễu EMI dạng xoắn đôi (*shielded twisted-pair*) đi tách biệt khỏi dây nguồn công suất BLDC/ECU** để chặn lỗi mất xung do nhiễu EMI gần ECU ([`#090`](../papers/01_fundamentals_overview_cycle/2025_Shehata_Schoen_Survey_Micro_Turbojet_Experimentation_Sensors.pdf) tr. 8).
  2. **Áp suất sau máy nén $P_{t3}$:** Cảm biến áp suất tuyệt đối piezo `0–8 bar` có ống giảm chấn nhiệt (`CP4` đỉnh `6,04 bar`).
  3. **Nhiệt độ khí xả $EGT$ ($T_{t5}$):** **Bắt buộc dùng vòng $\ge 3\text{–}4$ cặp nhiệt điện Type-K** vỏ Inconel 600 bố trí đối xứng theo chu vi tại trạm 5 lấy trung bình (`0–1.100 °C`, hằng số thời gian $\tau_{\text{EGT}} \approx 0,30\text{ s}$) — **không dùng 1 đầu dò đơn lẻ** vì phép đo 1 điểm lệch `> 10%` so với trung bình mặt cắt ở RPM thấp trên micro-turbojet ([`#089`](../papers/01_fundamentals_overview_cycle/2024_Lee_KARI_Integrated_Analysis_Model_Secondary_Flow_Micro_Turbojet.pdf) tr. 16).
  4. **Áp suất & Nhiệt độ cửa hút ($P_{t2}, T_{t2}$):** Tính tốc độ quy đổi $N_c = N / \sqrt{\theta_2}$ và ngưỡng Reynolds `RNI < 0,50` ở độ cao `9 km`.
  5. **Nhiệt độ gối ổ bi sau $T_{\text{brg,rear}}$:** RTD PT1000 bảo vệ nhiệt độ ổ sau **$< 200^\circ\text{C}$** ([`#039`](../papers/08_expendable_lowcost_additive_trends/1976_NASA_TM_X_3392_Small_LowCost_Expendable_Turbojet_Part1_Design_Fabrication.pdf) tr. 21).
- **Cơ cấu chấp hành (Actuators — siết ràng buộc động lực học bơm từ `#104`):**
  - **Bơm nhiên liệu bánh răng BLDC áp thấp (`2–6 bar`, lắp sát vòng ống góp 12 ống bay hơi):** yêu cầu định danh bệ thử đạt hằng số thời gian **$\tau_f \le 50\text{ ms}$** (mục tiêu `35 ms`) và **trễ vận chuyển đường ống $T_d \le 25\text{ ms}$** (chứng minh định lượng tại Mục 4.1 bên dưới từ mô hình thực đo `#104` tr. 6) + van điện từ ngắt nhiên liệu cứng (*hard shutoff solenoid*). Lưu lượng cấp gồm nhánh cháy (`5–38 g/s`) + nhánh bôi trơn ổ bi định lượng riêng **`~3%` (`0,83 g/s` SLS)** hạch toán tường minh trong TSFC ([`#089`](../papers/01_fundamentals_overview_cycle/2024_Lee_KARI_Integrated_Analysis_Model_Secondary_Flow_Micro_Turbojet.pdf) tr. 3, 16).
  - **Cụm Khởi động / Máy phát đồng trục PMG (Decision `D4`):** chế độ phát điện liên tục **`1,5 kW`** (`28 V DC`), chế độ khởi động BLDC ngắn hạn 5 giây đỉnh **`3,6 kW` (`3,8 N·m`)**, và **chế độ phanh tái sinh `3,5 kW`** (xả tải điện trở/sạc pin) khi giảm tốc đột ngột!

---

## 2. Kiến trúc Bộ Điều khiển Min–Max & Các Đường Giới hạn

Ở mỗi chu kỳ `5 ms`, FADEC tính lệnh lưu lượng nhiên liệu $\dot{m}_{f,\text{cmd}}$ qua bộ chọn **Min–Max** tất định:

$$\dot{m}_{f,\text{cmd}} = \max\!\Big(\dot{m}_{f,\text{decel,LBO}},\; \min\!\big(\dot{m}_{f,\text{PI}},\; \dot{m}_{f,\text{accel,surge}},\; \dot{m}_{f,\text{EGT}},\; \dot{m}_{f,\text{overspeed}}\big)\Big)$$

| Nhánh điều khiển | Quy luật toán học | Mục tiêu bảo vệ & Nguồn căn cứ |
|---|---|---|
| **Speed Governor (PI + Feedforward)** | $\dot{m}_{f,\text{ff}}(N) + K_p e_N + K_i \int e_N dt$ (có *anti-windup*) | Bám chính xác vòng quay đặt $N_{\text{cmd}}$ với độ vọt lố $< 0,3\%$ |
| **Accel Surge + $T_{t4}$ / EGT Limiter** | $(\dot{m}_f/P_{t3})_{\max}(N) \cdot P_{t3}$ (xem bảng [`fadec_schedules.json`](../control/fadec_schedules.json)) | Giữ đồng thời **$SM_{\text{trans}} \ge 8,5\%$** (vượt xa ngưỡng `>= 5%` Gate `G5.2`), $T_{t4} \le 1.280\text{ K}$ và $EGT \le 845^\circ\text{C}$ |
| **EGT Ceiling Trim** | Hãm tỷ lệ khi $EGT_{\text{sensed}} > 840^\circ\text{C}$, chặn trần $865^\circ\text{C}$ quá độ | Bảo vệ rotor tuốc-bin không làm mát (IN713C / MAR-M247 / ABD-900AM) |
| **Overspeed Governor & Hard Cut** | **Block 1 (`JE-180A` Al-2618):** kẹp mềm **`85% N`** thử nổ đầu / tối đa **`90,0% N` (`57.847 rpm`)**, cắt nhiên liệu cứng **`94,0% N`**.<br>**Block 2 (`JE-180T` Ti-6Al-4V):** kẹp thường `100,0%` (`64.274 rpm`), qual `107,0%`, cắt cứng **`108,5% N`** | Giữ Burst Speed $\ge 1,26$ và $T_{t3} < 200^\circ\text{C}$ cho bánh nén nhôm Block 1; mở khóa toàn bộ `800 N / M=0,8` khi lắp bánh nén Titan Block 2 |
| **Decel LBO Floor + PMG Braking** | $(\dot{m}_f/P_{t3})_{\min}(N) \cdot P_{t3}$ giữ $\phi_{\text{PZ}} \ge 0,425$ ($FAR \ge 0,0090$) khi giảm ga + bật phanh PMG `3,5 kW` | Giảm tốc `100% → 50%` trong `< 4 s` không tắt lửa; tại 50% không tải ổn định trở về `FAR = 0,0156 >= 0,014` ([`#013`](../papers/03_combustor_fuel_injection/1973_NASA_TM_X_2857_Annular_Combustor_Low_Cost_Turbojet.pdf) tr. 18) |

---

## 3. Logic Tự Khôi phục khi Hỏng Cảm biến (*Fail-Operational*, `#029` tr. 17)

Kế thừa kiến trúc điều khiển số tự học (*self-teaching fail-operational*) đã kiểm chứng chạy nổ trên tuốc-bin đơn trục của NASA ([`#029`](../papers/06_fadec_control_starting_diagnostics/1974_NASA_19740013282_Self_teaching_digital_computer_program_for_fail_operati.pdf) tr. 17 — *ranh giới: chứng minh trên GE J85-13 cỡ lớn, được chuyển thể và kiểm chứng trên ODE `JE-180`*):

| Sự cố cảm biến | Cơ chế phát hiện ($\le 20\text{ ms}$) | Hành động thay thế & Bảo vệ |
|---|---|---|
| **Mất tín hiệu $P_{t3}$** (đứt dây / chập $0\text{ bar}$ hoặc $> 8\text{ bar}$) | Kiểm tra dải hợp lệ $[0,8\,P_0;\; 7,5\text{ bar}]$ & tốc độ biến thiên | Tự tổng hợp $\hat{P}_{t3}(N)$ từ bảng học trạng thái ổn định; kích hoạt giới hạn tốc độ tăng lệnh ga (`6 %/s`) trên `96% N` chống vọt lố |
| **Mất tín hiệu tốc độ $N$** (đứt cảm biến Hall) | $N_{\text{meas}} < 15\%$ khi $P_{t3} > 1,3\text{ bar}$ hoặc xung mất liên tục | Chuyển sang xung EMF 3 pha dự phòng của PMG; nếu mất cả hai → nghịch đảo bảng $\hat{N}(P_{t3})$ + giới hạn tốc độ lệnh ga trên `96% N` |
| **Hỏng cả $N$ và $P_{t3}$ đồng thời** | Cả hai kênh báo lỗi | Chuyển về lịch nhiên liệu vòng hở $\dot{m}_f(\alpha_{\text{throttle}})$ giới hạn an toàn ở 85–90% lực đẩy để hoàn thành nhiệm vụ / hạ cánh an toàn |
| **Đứt cặp nhiệt điện EGT** | Điện áp hở mạch / nhiệt độ $< 100^\circ\text{C}$ khi đang cháy | Giới hạn cứng tỷ lệ $\dot{m}_f/P_{t3}$ theo bảng `CP1/CP4` không cho vượt $T_{t4} = 1.200\text{ K}$ |

---

## 4. Kết quả Kiểm chứng Mô phỏng Quá độ (`Gate G5.2 — 9/9 PASS_0D_MAP_PRELIMINARY`)

Trích trực tiếp từ [`control/transient_results.json`](../control/transient_results.json) (chu kỳ mô phỏng `5 ms`, `200 Hz`, SLS):

| Kịch bản kiểm thử | Thời gian đáp ứng $t_{95\%}$ | $N_{\text{cuối}}$ / Vọt lố | $SM_{\text{trans,min}}$ | $FAR_{\min}$ ($\phi_{\text{PZ}}$) | $EGT_{\max}$ | Đánh giá Gate `G5.2` |
|---|---:|---:|---:|---:|---:|---|
| **Khởi động mặt đất (`0 → 50%` Idle)** | **`5,28 s`** *(mồi lửa `1,74 s`, ngắt đề `3,76 s`)* | `50,0%` / `0%` | — | — | `745 °C` *(ước)* | **PASS** ($\le 7,0\text{ s}$, `#024` tr. 11) |
| **Tăng tốc gắt `75% → 100% N`** | **`1,765 s`** | `100,04%` / `0,27%` | **`11,41%`** | `0,0139` | **`827,1 °C`** | **PASS** ($< 5\text{ s}$, $SM \ge 5\%$) |
| **Tăng tốc tối đa `50% → 100% N`** | **`3,120 s`** | `100,07%` / `0,27%` | **`10,97%`** | `0,0156` | **`833,9 °C`** | **PASS** ($SM \ge 5\%$, $EGT \le 865^\circ\text{C}$) |
| **Giảm tốc gắt `100% → 50% N` (+PMG 3,5 kW)** | **`3,880 s`** | `49,86%` / `0,00%` | `21,34%` | **`0,00901` (`0,426`)** | `756,8 °C` | **PASS** ($< 4\text{ s}$, không LBO) |
| **Tiêm lỗi mất $P_{t3}$ tại $t=0,4\text{ s}$ (`75→100%`)** | **`2,190 s`** | `100,05%` / **`0,19%`** | **`11,41%`** | `0,0139` | `826,8 °C` | **PASS** (khôi phục không vọt lố, `#029`) |
| **Tiêm lỗi mất $N$ tại $t=0,4\text{ s}$ (`75→100%`)** | **`1,880 s`** | `100,05%` / **`0,18%`** | **`11,41%`** | `0,0139` | `826,8 °C` | **PASS** (khôi phục không vọt lố, `#029`) |

> **Cảnh báo hiệu chuẩn (Coupling Loop L1):** Các bảng $(\dot{m}_f/P_{t3})_{\max/\min}$ trong [`control/fadec_schedules.json`](../control/fadec_schedules.json) **bắt buộc phải cập nhật lại** sau khi có bản đồ máy nén 3D URANS (`SU2` Step 4.1) và kết quả thử nghiệm cháy nguội/LBO thực tế (`OpenFOAM` Step 4.2 + thử trên giàn đo + xác thực **HIL** theo [`#090`](../papers/01_fundamentals_overview_cycle/2025_Shehata_Schoen_Survey_Micro_Turbojet_Experimentation_Sensors.pdf) tr. 15).

### 4.1. Kiểm toán Độ nhạy Trễ & Quán tính Bơm Nhiên liệu BLDC (từ `#104` tr. 6)

Bài báo thực nghiệm trên động cơ nhỏ `iSTC-21v` ([`#104`](../papers/06_fadec_control_starting_diagnostics/2022_Fozo_Andoga_Advanced_Control_Electric_Fuel_Oil_Pump_Small_Turbojet.pdf) tr. 6, PT 3) chỉ ra bơm nhiên liệu–dầu điện BLDC có thể mang hằng số thời gian $T = 0,30\text{ s}$ kèm **trễ vận chuyển thuần $T_d = 0,60\text{ s}$**. Mô phỏng trực tiếp độ trễ rời rạc $e^{-T_d s}/(\tau_f s + 1)$ trên ODE 200 Hz của `JE-180` (`control/transient_results.json → bldc_pump_deadtime_sensitivity_104`) chứng minh **giảm tốc gắt `100% → 50% N` (`< 4,0 s`) là ràng buộc chặt nhất khóa thiết kế phần cứng bơm**:

| Cấu hình bơm BLDC & đường ống | $\tau_f$ / $T_d$ [s] | Tăng tốc `75→100%` $t_{95}$ (Vọt lố) | Giảm tốc `100→50%` $t_{95}$ ($N$ lúc 5,3 s) | Đạt đồng thời Gate `G5.2` |
|---|---:|---:|---:|---|
| **`JE-180` Chuẩn (lắp sát vòng góp)** | `0,035 / 0,000` | `1,765 s` (`0,27%`) | **`3,880 s`** (`49,87%`) | **PASS** |
| **Biên trần kỹ thuật đề xuất (`MaxSpec`)** | **`0,050 / 0,025`** | **`1,865 s`** (`0,27%`) | **`3,990 s`** (`49,89%`) | **PASS (Đúng biên `< 4,0 s`)** |
| Đường ống dài suy giảm (`100 ms`) | `0,100 / 0,100` | `2,200 s` (`0,29%`) | **`4,345 s`** (`49,98%`) | **FAIL Decel (`> 4,0 s`)** |
| Bơm `iSTC-21v` chưa giảm trễ (`#104` tr. 6) | `0,300 / 0,600` | **`4,115 s`** (`0,82%`, chậm 2,33×) | **`> 5,3 s`** (`60,14%`, không về kịp Idle!) | **FAIL Decel** |

- **Hệ quả thiết kế bắt buộc cho `JE-180`:** Lắp bơm bánh răng BLDC **áp sát tối đa vòng ống góp 12 ống bay hơi**, ống dẫn cứng đường kính nhỏ đã xả khí hoàn toàn, và đo định danh bệ thử trước khi tích hợp để khóa **$\tau_f \le 50\text{ ms}$ & $T_d \le 25\text{ ms}$** (hoặc bổ sung van xả hồi nhanh / tăng phanh tải PMG nếu buộc phải đặt bơm xa).

---

## 5. Dự phòng Khởi động Windmill (Decision `D4`) & Ranh giới Giám sát Mặt đất

1. **Dự phòng Khởi động Quay tự do trên không (*Air-Launch Windmilling*, Decision `D4`):**
   - **Bằng chứng thực nghiệm trong kho:** Trên micro-turbojet `MTE-D` (`D = 12 cm`, [`#102`](../papers/06_fadec_control_starting_diagnostics/2013_Xia_Windmill_Starting_Characteristics_MTE_D_Micro_Turbine.pdf) tr. 5–9, `ENGINE HOT-FIRE`), bao đánh lửa bằng dầu hỏa đạt được ở $Ma_0 \in [0,045; 0,315]$, $FAR \in [2,38\%; 7,78\%]$, $T_{\min} = 465\text{ K}$, $N_{\min} = 6.000\text{ rpm}$, tổng thời gian lên `80% N` là `35,6 s` (giai đoạn windmill `25,7 s`). Ở cỡ lớn hơn, động cơ thuần điện `Microturbo TR40` (`350 daN`, bơm BLDC `270 VDC`, [`#109`](../papers/08_expendable_lowcost_additive_trends/2008_Rideau_AIAA_2008_4590_Microturbo_TR60_TR40_Bypass_Turbojet.pdf) tr. 9–11, `ENGINE HOT-FIRE`) đã kiểm định `> 200` lần khởi động windmill tới độ cao `20.000 ft / Mach 0,9` với nhiên liệu `-35 °C` và méo dòng cửa hút $DC_{60} < -1,2$.
   - **Áp dụng cho `JE-180`:** Giữ sẵn logic dự phòng nhánh đánh lửa mồi & lịch nhiên liệu riêng khi $N_{\text{windmill}} \ge 10\text{–}15\%\ N$ (`6.400–9.600 rpm`) ở vùng $Ma_0 \approx 0,15\text{–}0,40$, chỉ kích hoạt cho nhiệm vụ phóng trên không sau khi thử bệ thổi gió mặt đất.
2. **Ranh giới Tuyệt đối giữa FADEC Bay (200 Hz) & Bản sao số / AI Giám sát Mặt đất ($\ge 1\text{ s}$):**
   - **Cấm 100% LLM/ML trong vòng kín FADEC 200 Hz** (được củng cố thêm bởi [`#114`](../papers/09_ai_turbomachinery_performance/2026_Fang_AI_Gas_Turbine_Combustor_Design_Review.pdf) tr. 6, [`#116`](../papers/10_llm_agents_cad_cfd_mdo/2024_Makatura_MIT_LLMs_Design_Manufacturing_Pipeline_Part1.pdf) tr. 11–12 và [`#118`](../papers/11_ai_llm_am_process_quality/2025_Jadhav_CMU_LLM_3D_Print_Monitor_Control.pdf) tr. 13).
   - Các mô hình Bản sao số / phát hiện suy thoái kiểu [`#105`](../papers/06_fadec_control_starting_diagnostics/2023_Hu_Digital_Twin_Gas_Turbine_Performance_Fault_Warning.pdf) tr. 18–21 (chu kỳ $\ge 1\text{ s}$, cảnh báo bám bẩn/nứt cánh trên LM2500+) hoặc [`#103`](../papers/06_fadec_control_starting_diagnostics/2021_Xiong_Digital_Twin_AeroEngine_Intelligent_Predictive_Maintenance.pdf) chỉ được phép chạy ở **trạm mặt đất hậu kiểm / bệ thử** để chẩn đoán sức khỏe sau mỗi lượt chạy nổ, tuyệt đối không ghi đè lệnh điều khiển thời gian thực.
