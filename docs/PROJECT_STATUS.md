# Trạng thái Dự án `jet_engine` — Động cơ Turbojet 1 Trục `JE-180` (`PROJECT_STATUS.md`)

> **Cập nhật lần cuối:** 2026-12-09  
> **Đặc tả cơ sở:** [`docs/spec-engine-baseline.md`](spec-engine-baseline.md) (`JE-180` v1.1, Approved `Gate G0 PASSED` + 118-PDF Hardening)  
> **Kế hoạch tổng thể:** [`docs/plan-turbojet-design-workflow.md`](plan-turbojet-design-workflow.md) (7 Phase — 18 Step)  
> **Đặc tả FADEC:** [`docs/spec-fadec-control.md`](spec-fadec-control.md) (`200 Hz / 5 ms`, Zero-AI-in-Loop)  
> **Kho tài liệu cục bộ:** 118 PDF hợp lệ · 3.867 trang · 673,87 MB ([`papers/_research_index/bang-chung.md`](../papers/_research_index/bang-chung.md), `SHA-256: 118/118 MATCH`, `next_id = 119`; `#032` giữ nguyên cách ly `REF`)

---

## 1. Bảng Tiến độ các Phase & Cổng Kiểm chứng (Tách rạch ròi Mức Kiểm chứng)

| Phase | Step | Trạng thái | Cổng kiểm chứng | Hồ sơ / Đầu ra đã xác minh |
|---|---|---|---|---|
| **Phase 0** | Step 0.1 — Spec & Config Freeze | **DONE** | `G0` **PASSED** | `docs/spec-engine-baseline.md`, `docs/plan-turbojet-design-workflow.md`, `configs/requirements.yaml`, `configs/materials.yaml`, `configs/solver_contracts.yaml` |
| **Phase 1** | Step 1.1 — 0D On-Design Real-Gas Cycle & Validation | **DONE** | `G1.1` **PASSED (9/9)** | `cycle/thermo.py`, `cycle/on_design.py`, `cycle/validation.py`, `cycle/design_point.json`, `cycle/trade_pareto.csv`, `cycle/validation_report.json` |
| **Phase 1** | Step 1.2 — 0D Off-Design Envelope & Corner Loads | **DONE** | `G1.2` **PASSED (5/5)** | `cycle/off_design.py`, `cycle/flight_envelope.csv`, `cycle/corner_loads.json`, `cycle/verify_gates.py`, `cycle/gate_g1_report.json`, `cycle/test_cycle.py` |
| **Phase 2** | Step 2.1 — 1D Mixed-Flow Compressor + Crossover Diffuser | **DONE** | `G2.1` **PASSED (8/8)** | `aero1d/compressor_1d.py`, `aero1d/compressor_1d.json`, `aero1d/meridional_profile.csv` |
| **Phase 2** | Step 2.2 — 1D Annular Combustor (Vaporizer vs Simplex+Swirler) | **DONE** | `G2.2` **PASSED (7/7)** | `aero1d/combustor_1d.py`, `aero1d/combustor_1d.json` |
| **Phase 2** | Step 2.3 — 1D Turbine (Axial vs Radial Trade) & $A_n N^2$ | **DONE** | `G2.3` **PASSED (8/8)** | `aero1d/turbine_1d.py`, `aero1d/turbine_1d.json`, `aero1d/turbine_trade_matrix.csv` (`SELECT_AXIAL_1STAGE`) |
| **Phase 2** | Step 2.4 — Rotor-Shaft, Bearings ($d_m N$), Axial Thrust & 2D SVG | **DONE** | `G2.4` **PASSED (8/8)** | `mech/rotor_layout.py`, `mech/axial_thrust_balance.json`, `mech/secondary_air_budget.json`, `mech/prelim_rotor_modes.json`, `mech/engine_layout_2d.svg`, `aero1d/gate_g2_report.json` |
| **Phase 3** | Step 3.1 — Parametric 3D CAD (`ParaBlade` + `CadQuery` + Watertight STL/OBJ) | **DONE** | `G3.1` **PASSED (5/5)** *(STEP BRepCheck pending WSL2)* | `cad/nurbs_blades.py`, `cad/engine_assembly.py`, `cad/parablade/*.cfg`, `cad/cadquery/build_je180_assembly.py`, `cad/mesh/*.stl` (8/8 watertight), `cad/je180_3d_viewer.html` |
| **Phase 3** | Step 3.2 — Part Consolidation BOM & Deterministic 3D DfAM Audit | **DONE** | `G3.2` **PASSED (7/7)** | `cad/consolidated_bom.csv` (40 parts / 3 monoliths), `dfam/dfam_audit.py`, `dfam/dfam_audit.json`, `dfam/cnc_allowance_map.json`, `dfam/gate_g3_report.json` |
| **Phase 4** | Step 4.1–4.3 — 3D CFD/CHT (`SU2` + `OpenFOAM`) | **TEMPLATES READY** | `G4.1–G4.3` **`PENDING_3D_SOLVE`** | `scripts/setup_wsl2_stack.sh`, `cfd/su2/{compressor,turbine}_rans.cfg`, `cfd/openfoam/combustor_reacting/*`, `cfd/validate_solver_contracts.py`, `cfd/solver_contract_status.json` |
| **Phase 4** | Step 4.4–4.5 — Tiền kiểm Kết cấu (1D Disk FEM), Khe hở Lạnh→Nóng & ISO 1940 | **PRELIM DONE + TEMPLATES READY** | `G4.4–G4.5` **`PRELIM_PASS` / `PENDING_3D_SOLVE`** | `fea/prelim_structural_clearance.py`, `fea/structural_prelim_report.json`, `fea/cold_to_hot_clearance.json`, `fea/unbalance_response.csv`, `fea/calculix/*.inp`, `fea/ross/run_je180_ross.py` |
| **Phase 5** | Step 5.1 — Inlet S-Duct (Wellborn) & Convergent Nozzle 3D CFD | **TEMPLATES READY** | `G5.1` **`PENDING_3D_SOLVE`** | `cfd/openfoam/nozzle_and_sduct/*`, `cfd/solver_contract_status.json` |
| **Phase 5** | Step 5.2 — Nonlinear Transient ODE & Digital FADEC Spec | **DONE (0D Map)** | `G5.2` **`PASS_0D_MAP_PRELIMINARY` (9/9)** | `control/transient_sim.py`, `control/fadec_schedules.json`, `control/transient_results.json`, `control/transient_traces.csv`, `docs/spec-fadec-control.md` |
| **Phase 6** | Step 6.1 — GD&T Stack-Up (5 Chains) & Hybrid LPBF+CNC Process Plan | **DONE** | `G6.1` **PASSED (5/5 chains)** | `mfg/gdt_and_lpbf_plan.py`, `mfg/gdt_stackup_report.json`, `mfg/process_plan_lpbf_cnc.json` |
| **Phase 6** | Step 6.2 — LPBF Window, Distortion Pre-Check & IN718 Coupon QA Plan | **PLAN READY** | `G6.2` **`PRELIM_PLAN_PASS` / `PENDING_COUPON_AND_3D_SIGN_OFF`** | `mfg/lpbf_process_window.json`, `mfg/distortion_report.json`, `mfg/coupon_test_plan.md` |

---

## 2. Kết quả Đã Khóa từ Phase 1–3 (Tóm tắt Mốc Cơ sở)

- **Phase 1 (`G1.1–G1.2` PASSED, 9/9 unit tests OK):**
  - `JE-180` SLS (`800,00 N`, `PR = 4,50`, `Tt4 = 1.200 K`): $\dot{m}_a = 1,3488\text{ kg/s}$, `TSFC = 0,12395 kg/(N·h)` (buồng đốt) → **`0,12767 kg/(N·h)`** sau khi hạch toán nhánh bôi trơn ổ bi *total-loss* `3,0%` (`0,826 g/s`, `#089` tr. 3, 16; nhánh không tiết lưu `1/13` kiểu JetCat P300-RX đẩy TSFC lên `0,13428 > 0,132`!), `Tt3 = 211,4 °C`, `EGT = 756,8 °C`, `NPR = 1,954 (choked)`, `A9_geom = 57,16 cm²`.
  - Đối chứng gốc không chỉnh hệ số: NASA `#040` SLS (`F +0,16%, SFC +0,48%, EGT -0,04%`), Table II Hot-Fire (`-0,55% / -0,90%`), JetCat P80 `#004` (`+2,67% / -2,60%`). Off-design hội tụ `37/37 (100%)`, `CP4 (SL M=0,8)` `Tt3 = 251,9 °C` khóa Ti-6Al-4V.
- **Phase 2 (`G2.1–G2.4` PASSED, 5/5 unit tests OK):**
  - Máy nén dòng hỗn hợp `D2 = 158 mm, N = 64.274 rpm, cone 70°, backsweep -48°, Z = 10+10`, `M1_rel_tip = 1,198 <= 1,22`, `M2 = 0,920`, `Z_diff = 25`, `Aungier L = 0,322 <= 0,333`.
  - Buồng đốt khuyên *one-sided-air-entry* `OD 220 mm, Liner 78–174 mm, L = 120 mm`, `U_ref = 12,71 m/s`, $\tau_{\text{res,hot}} = 3,09\text{ ms}$, chia gió `100,0%`, Option A (**12 ống vaporizer lòng trơn LPBF**, cấm lattice/tổ ong `#097/#098`, loại trừ `#099`, bắt buộc thử đốt khí quyển hở `#108` tr. 12) ưu tiên + Option B (`12` swirler `SN = 1,069`) dự phòng.
  - Tuốc-bin 1 tầng hướng trục `D_m = 128 mm`, `NGV throat = 29,59 cm² ± 1,5%`, `Z = 23/31`, `AnN2 = 4,28e10 <= 4,50e10`, **IN718 bị khóa cấm**.
  - Trục rỗng `48/40 mm`, ổ `7004C/HQ1 Si3N4` (`dm*N = 1,993M`, `107%: 2,132M <= 2,2M`, **cấm ổ chặn bôi mỡ `#107` tr. 3**), lực dọc trục tiến một chiều `+206..+531 N`, `L10 = 2.219–3.235 h`, và **khe cách nhiệt stator `2,5 mm` (`>= 2,0 mm`) tại khớp `M1–M2`** (`#087` tr. 6).
- **Phase 3 (`G3.1–G3.2` PASSED, 2/2 unit tests OK):**
  - `8/8` khối STL đặc kín 2-manifold (`0` lỗi cạnh/tam giác), cổ NGV 3D = `29,590 cm²` (`0,000%` sai lệch), tổng khối lượng khô 3D CAD = `12,63 kg`, BOM **40 chi tiết chính** *(đã nâng cấp vòng 3× đầu dò EGT `#089` + dây RPM chống nhiễu EMI `#090`)* / **3 khối LPBF IN718 (`M1/M2/M3`)**, góc treo `< 45°`: `M1 = 0,00%`, `M3 = 0,00%`, `M2 = 0,06%`.

---

## 3. Kết quả Mới Khóa từ Gói Phương án 1 (Phase 4-Prelim, Phase 5.2, Phase 6.1–6.2 & Bộ Khung WSL2)

- **Tiền kiểm Kết cấu 1D Axisymmetric Disk FEM, Khe hở Lạnh→Nóng & ISO 1940 (`fea/prelim_structural_clearance.py`, 3/3 unit tests OK):**
  - **Phát hiện sớm cực giá trị (Loop L5):** Mô hình FEM đĩa tròn xoay biến thiên chiều dày chứng minh nếu khoan lỗ trục thông suốt `20 mm` xuyên tâm đĩa tuốc-bin nóng sẽ đẩy ứng suất lỗ trục lên `651 MPa` (`SF = 0,95` chảy dẻo cục bộ trên IN713C!). Chốt kiến trúc **cổ trục đặc (*solid-cob*) nối bích/răng Hirth kiểu NASA `#039`** giúp kéo ứng suất xuống **`393,9 MPa` (`SF = 1,57–1,72`)** và nâng **Burst Speed Ratio lên `1,431` (IN713C) / `1,493` (ABD-900AM) / `1,507` (MAR-M247)** (vẫn đạt `1,337–1,409 >= 1,20` ở `107% N`!).
  - **Bánh nén Ti-6Al-4V:** Burst Speed Ratio `1,375` (`CP1`) / `1,327` (`CP4` nóng SL M=0,8) / `1,261` (`CP8` 107%); Goodman HCF `113,1–199,6 MPa >= 68,95 MPa` (`#007` tr. 79).
  - **Khe hở Đỉnh cánh Lạnh → Nóng (*Cold-to-Hot Stack-Up*, `Zero-Rub = True`):**
    - Máy nén: gia công nguội **`0,38 mm`** (exit) / **`0,36 mm`** (inducer) → chạy nóng SLS **`0,2816 mm`** (`TCR = 2,55%`, đúng tâm `[0,20; 0,35] mm`) và pinch 107% vỏ lạnh **`0,296 mm`**.
    - Tuốc-bin: gia công nguội **`0,37 mm`** → chạy nóng SLS **`0,2970 mm`** (`1,79% h5`) và snap thermal pinch **`0,1923 mm`**.
  - **Động lực học Trục cập nhật khối lượng CAD 3D (`m_rot = 4,352 kg`, `J_rotor = 0,005894 kg·m²`) & ISO 1940:**
    - Quét độ cứng gối đỡ `0,5× – 2,0× K_nom` (`4–16 MN/m`): mode thân cứng `12,1k–28,0k rpm` (`>= 37,7%` dưới 70% N), mode uốn 1 bảo thủ **`96,3k–98,4k rpm` (`+40,0% đến +43,1% >= 20%` trên 107% N)**.
    - Đáp ứng mất cân bằng **ISO 1940 G2.5**: biên độ chạy `70–107% N` tối đa **`0,713 µm p-p`** (G1.0: `0,285 µm p-p`), đỉnh vượt cộng hưởng **`6,62 µm p-p`** (`< 12,7 µm` của NASA `#039` tr. 21), `log_dec = 0,363 > 0,1`.
- **Phase 5 · Step 5.2 — Quá độ Phi tuyến & Đặc tả FADEC 200 Hz (`docs/spec-fadec-control.md`, `G5.2` 9/9 `PASS_0D_MAP_PRELIMINARY`, 3/3 unit tests OK):**
  - Khởi động mặt đất (BLDC `3,6 kW` đỉnh 5 s, mồi lửa `15% N`): **`5,28 s <= 7,0 s`**.
  - Tăng tốc gắt `75% → 100% N`: **`t95 = 1,765 s < 5 s`**, `minSM = 11,41% >= 5%`, `maxEGT = 827,1 °C`.
  - Tăng tốc tối đa `50% → 100% N`: **`t95 = 3,120 s`**, `minSM = 10,97%`, `maxEGT = 833,9 °C`.
  - Giảm tốc gắt `100% → 50% N` (kèm phanh tái sinh PMG `3,5 kW` của Decision `D4`): **`t95 = 3,880 s < 4 s`**, `minFAR = 0,00901` ($\phi_{\text{PZ}} = 0,426 \ge 0,42$, không tắt lửa; 50% không tải ổn định trở về `0,0156 >= 0,014`).
  - **Kiểm toán độ trễ bơm BLDC (`#104` tr. 6):** Giảm tốc `< 4 s` là ràng buộc chặt nhất — khóa trần phần cứng bơm lắp sát vòng góp **$\tau_f \le 50\text{ ms}, T_d \le 25\text{ ms}$** (`t95,decel = 3,990 s < 4 s`); nếu lên `100/100 ms` giảm tốc trượt `4,345 s`, còn mức `300/600 ms` của `#104` làm giảm tốc kẹt `60,14% N` sau `5,3 s` và tăng tốc chậm 2,33× (`4,115 s`). Đã bổ sung vòng `>= 3–4` đầu dò EGT (`#089`), chống nhiễu EMI dây RPM + kiểm thử HIL (`#090`), dự phòng bao Windmill (`#102/#109`) và ranh giới Digital Twin mặt đất `>= 1 s` (`#105`).
  - Tiêm lỗi mất cảm biến $P_{t3}$ và $N$ (`#029` tr. 17): tự khôi phục trong `<= 20 ms`, hoàn tất tăng tốc (`1,88–2,19 s`), vọt lố `<= 0,19%`, không surge.
- **Phase 6 · Steps 6.1–6.2 — GD&T Stack-Up, Quy trình Hybrid LPBF+CNC & Kế hoạch Coupon (`mfg/`, 2/2 unit tests OK):**
  - **5/5 chuỗi dung sai GD&T đạt (Worst-Case & 3σ RSS):** khe hở đỉnh nóng nén (`WC [0,187; 0,377] mm`), tuốc-bin (`WC [0,210; 0,384] mm`, snap pinch `WC_min = 0,105 mm > 0`), bu-lông kéo tâm M12 giữ `75,5%` lực siết nóng (`32,5 kN >= 18 kN`), và chứng minh định lượng cổ **NGV in thô lệch `2,47% > 1,5%`** nên bắt buộc qua **AFM/CNC + thổi nguội (`1,00% <= 1,5%`, `#018` tr. 3)**.
  - Biến dạng ước lượng *inherent strain* sau khử ứng suất trên bàn in đạt tối đa **`34,2% < 50%`** lượng dư CNC; đã nâng cấp [`mfg/coupon_test_plan.md`](../mfg/coupon_test_plan.md) & `process_plan_lpbf_cnc.json` theo bằng chứng `#100/#108/#117/#118`: bổ sung **soi tế vi SEM/OM bắt buộc (0 chuỗi pha Laves/$\delta$, 0 LoF)** + **kéo nóng ASTM E21 ở `650 °C`** (vì mật độ `> 99,5%` và cùng VED chưa đủ bảo đảm độ dẻo, `#100` tr. 10, 13), khóa hiệu chuẩn riêng theo từng máy LPBF (`#117`), tách ranh giới cấm ngoại suy `SEBM ≠ LPBF` (`#100`) & `MEX/FDM ≠ LPBF` (`#118`), và bổ sung nguyên công `OP80` **thử đốt khí quyển hở buồng đốt `M2` chạy Jet-A** (`#108` tr. 12).
- **Bộ khung Turnkey Cloud / Colab 2A (`cloud/je180_cloud_bundle.zip`, `cloud/JE180_Colab_3D_CAD_ROSS_CalculiX.ipynb`, `cfd/validate_solver_contracts.py`):**
  - **`7/7 TEMPLATE_READY`** (khớp 100% điều kiện biên `JE-180`, khóa cấm IN718 trên rotor `.inp`), **`7/7` cổng 3D (`G3.1 STEP`, `G4.1–G4.5`, `G5.1`) giữ nguyên trạng thái trung thực `PENDING_3D_SOLVE`** chờ chạy thực tế trên Google Colab / Cloud Ubuntu VM.
- **Lộ trình 2 Giai đoạn đã khóa (`Block 1 JE-180A` → `Block 2 JE-180T`, dùng chung 100% vỏ `M1/M2/M3`, trục, ổ bi và tuốc-bin):**
  - **Block 1 (`JE-180A` — Bánh nén Nhôm `Al 2618-T61` CNC, `m = 1,056 kg`):** kẹp FADEC mềm `85% N` (`464 N`, `T_t3 = 168 °C`, `Burst = 1,370`) đến tối đa **`90% N` (`57.847 rpm`, `554 N`, `T_t3 = 182 °C SLS / 195 °C SL M=0,5`, `Burst = 1,266 >= 1,20`, cắt cứng `94% N`)**; giữ nguyên khe hở cửa ra nguội **`0,38 mm`** (góc côn `70°` tự bù giãn nở trục+kính cho khe nóng `0,293 mm` nằm giữa `[0,20; 0,35] mm`), chỉ phay lùi thêm **`+0,02 mm`** bán kính ở inducer; mode uốn trục vọt lên `102.146 rpm` (`+65%`). *(Cấm chạy 100% N với Al-2618: `Burst = 1,079 < 1,20`!)*
  - **Block 2 (`JE-180T` — Nâng cấp lắp thẳng bánh nén `Ti-6Al-4V`, `m = 1,695 kg`):** cân bằng động lại ISO 1940 G1.0 + mở khóa phần mềm FADEC lên `100% N` (`800 N`, `PR = 4,50`) & `107% N` (`1.008 N`), đáp ứng bay sát biển `Mach 0,8` (`T_t3 = 252 °C`, `Burst = 1,327`). Cả `ROSS` và `CalculiX 3D` trên Colab đều tự động kiểm chứng song song cả 2 Block trong 1 lượt chạy!

---

## 4. Bước Tiếp theo (Phương án 2A — Chạy 3D trên Google Colab Miễn phí & Cloud Ubuntu VM)

> **Ghi chú phần cứng cục bộ:** Máy Windows hiện tại (`Pentium G4400`, `3,94 GB RAM`, `VT-x = False`, ổ `C:` còn `7,7 GB`) không chạy WSL2/3D CFD trực tiếp → đã chuyển sang **Phương án 2A** (đóng gói bundle nhẹ **`246,7 KB`** tại `cloud/je180_cloud_bundle.zip`, 3/3 unit test `cloud/test_cloud_2a.py` PASS).

1. **Chặng 1 — Miễn phí trên Google Colab (`~5–8 phút`, 0 đồng):** Mở `cloud/JE180_Colab_3D_CAD_ROSS_CalculiX.ipynb` trên `colab.research.google.com` → upload `cloud/je180_cloud_bundle.zip` → Run All để chạy thật **`CadQuery STEP BRepCheck` (`G3.1`)**, **`ROSS Timoshenko` (`G4.5`)**, và **`Gmsh C3D10 + CalculiX 3D` (`G4.4`)** → tải `je180_cloud_results.zip` về máy Windows chạy: `python -X utf8 cloud/import_cloud_results.py <đường_dẫn_zip>`.
2. **Chặng 2 — Cloud Ubuntu VM (`16 vCPU / 32–64 GB RAM`) cho 3D CFD/CHT nặng (`G4.1–G4.3`, `G5.1`):** Upload `cloud/je180_cloud_bundle.zip` → chạy `bash cloud/setup_ubuntu_cloud_vm.sh` → chạy MPI `SU2` / `OpenFOAM` theo hướng dẫn `cloud/JE180_Cloud_3D_Guide.md` → kéo `je180_cloud_results.zip` về nhập cổng.
3. **Nạp 2 nhóm PDF P0 còn thiếu vào `papers/00_inbox/` (rồi chạy `Cập nhật kho`):** *(nhóm buồng đốt vaporizer & AM đã được nạp trong đợt `#085–#118`: `#095, #097, #098, #099` — lưu ý `#099` có cảnh báo mâu thuẫn nội tại hình học/thử nghiệm trong `bang-chung.md`)* còn thiếu: (a) đường cong rão LMP `750–950 °C` cho IN713C / MAR-M247 / ABD-900AM và (b) OEM Datasheet Nhóm `12` (`Kratos TDI-J85`, `PBS TJ100` / `EASA.E.098`).
