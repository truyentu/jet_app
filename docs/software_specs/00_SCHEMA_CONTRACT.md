# Hợp đồng Schema Chuẩn Chung — Phần mềm Thiết kế Turbojet 1 Trục (`00_SCHEMA_CONTRACT.md`)

> **Phiên bản:** `1.0` · **Ngày chốt:** 2026-12-09  
> **Cơ sở kiến trúc:** Đã khóa qua phiên `/grill-me` (10 quyết định) · **Kho bằng chứng:** 118 PDF cục bộ ([`bang-chung.md`](../../papers/_research_index/bang-chung.md), `SHA-256: 118/118 MATCH`)  
> **Công cụ kiểm tra tự động:** [`docs/software_specs/validate_specs.py`](validate_specs.py)  
> **Golden Benchmark đối chứng:** Dự án [`JE-180`](../spec-engine-baseline.md) (`800 N SLS`, `OD 220 mm`, `27/27` unit tests PASS)

---

## 1. Tóm tắt 10 Quyết định Kiến trúc Phần mềm (Bất biến cho cả 8 Đợt)

1. **Phạm vi động cơ:** Turbojet 1 trục cỡ nhỏ (`20–2.000 N`): 1 tầng nén ly tâm/dòng hỗn hợp + buồng đốt vòng + 1 tầng tuốc-bin hướng trục/hướng tâm.
2. **Hình thái sản phẩm:** Desktop App bản địa Windows dùng **Python `PySide6 / Qt` + 3D viewport nhúng**.
3. **Mô hình tính toán (Compute):** **Hybrid (Local + Remote Compute Worker)** — `0D / 1D / 1D-FEM / STL / Quá độ` chạy tức thì cục bộ; 3D nặng (`CalculiX / ROSS / SU2 / OpenFOAM`) hỗ trợ chạy cục bộ (nếu cài) hoặc đẩy sang Remote Linux VM / Colab Worker qua giao thức job chuẩn.
4. **Vòng lặp cải thiện (AI + Optimizer):** **Bán tự động phân tầng an toàn** — tự lặp khép kín tối đa `N` vòng ở tầng nhanh cục bộ (**Deterministic Solver & Gates** + **Numerical Optimizer** tinh chỉnh biến liên tục + **Cloud LLM Advisor RAG 118 PDF** chẩn đoán nút thắt & đề xuất đổi kiến trúc rời rạc); **bắt buộc kỹ sư duyệt** trước khi chốt phương án hoặc đẩy job 3D nặng lên Remote Worker.
5. **Backend LLM:** **Chỉ dùng Cloud LLM API** (Gemini / OpenAI API; khóa API lưu ngoài repo/log) kết hợp **RAG 100% cục bộ** trên `papers/_research_index/fulltext.sqlite` + `bang-chung.md`.
6. **Thứ tự triển khai:** Hoàn tất trọn bộ **8 đợt `/boost` khảo sát sâu 118 PDF trước** → gộp kiểm chứng `master_parameter_graph.yaml` → rồi mới lập trình Desktop App.
7. **Đầu ra chuẩn mỗi đợt:** **Đầu ra kép** gồm file đặc tả Markdown (`XX_<subsystem>_spec.md`) + file lược đồ YAML máy đọc được (`schemas/XX_<subsystem>.yaml`).
8. **Tổ chức kho mã nguồn:** Ngay trong workspace `c:\Users\PC\Documents\jet_engine`, bảo toàn 100% code & 27 tests của `JE-180`, dùng `JE-180` làm Golden Benchmark.
9. **Xử lý 2 nhóm P0 còn thiếu:** Gắn cờ tường minh **`DATA_GAP_P0`** (tuyệt đối không bịa số) tại đúng vị trí thiếu **đường cong rão LMP `750–950 °C`** và **OEM Datasheet Nhóm `12`**.
10. **Phạm vi MVP v1.0:** `PySide6` Desktop App chạy trọn vòng lặp cục bộ (**Spec Editor → 0D Cycle → 1D Aero/Mech → 3D Viewer nhúng → 1D Disk FEM / Clearance / Rotordynamics → Deterministic Gates → Numerical Optimizer + Cloud LLM Advisor RAG**) + nút **Xuất/Nhập Job Bundle** cho Remote 3D `CalculiX/ROSS/CFD`; v1.1 mở rộng Remote SSH/API tự động & UI sâu cho FADEC/DfAM/GD&T.

---

## 2. Danh mục Chính thức 8 Đợt `/boost` (Subsystem Registry)

Mỗi đợt `/boost` chỉ chịu trách nhiệm cho đúng `subsystem_id` của mình và phải tuân thủ **quy tắc kiểm chứng trên PDF gốc** của [`AGENTS.md`](../../AGENTS.md) (`tra_cuu.py --page` / `--render` PNG với bản scan, bộ slide hoặc font Symbol lỗi `µm → mm` ở `#085/#093/#098`, tr. 7 mất OCR ở `#108`).

| Đợt | `pass_id` | `subsystem_id` (tên tệp chuẩn) | Phạm vi chuyên môn | Nguồn chính (`Primary` + `Secondary` trọng yếu) |
|---|---|---|---|---|
| **Đợt 1** | `01` | `01_cycle_thermo_cht` | Chu trình Brayton 0D khí thực, off-design, quy luật tỷ lệ, truyền nhiệt CHT nội bộ & hạch toán dòng phụ/bôi trơn | Nhóm `01` (`#001–#004, #085–#090`) + `#039, #040, #062` *(gắn `DATA_GAP_P0` cho OEM Nhóm `12`; cấm PT lỗi `#002`)* |
| **Đợt 2** | `02` | `02_compressor_diffuser` | Máy nén ly tâm / dòng hỗn hợp (`splitter`, `backsweep`, `Ns`, `M1_rel_tip`), *crossover/pipe/vaneless diffuser* (`VGR`, `Aungier L`), tổn thất khe hở đỉnh & bản đồ đặc tính | Nhóm `02` (`#005–#012, #091, #092`) + `#007` (khí động, 332 tr. đọc theo chương), `#038, #046–#048, #050` |
| **Đợt 3** | `03` | `03_combustor_injection` | Buồng đốt khuyên (*one-sided-air-entry*), chia gió 100%, phun nhiên liệu (*Vaporizer / Swirler+Simplex / Slinger*), LBO, Pattern Factor & đa nhiên liệu | Nhóm `03` (`#013–#017, #093–#098`) + `#014` (144 tr. đọc theo mục), `#042, #052, #086, #108` *(cấm PT lỗi `#015`; **cấm lấy thông số định cỡ từ `#099`**)* |
| **Đợt 4** | `04` | `04_turbine_hot_section` | Tuốc-bin 1 tầng hướng trục vs hướng tâm (`AnN2`, `psi_t`, `R_hub`, cổ `NGV ±1,5%`), phần nóng không làm mát, vật liệu siêu hợp kim & khóa cấm `IN718` trên rotor | Nhóm `04` (`#018–#021, #100, #101`) + `#019` (392 tr. đọc chương Axial & Radial), `#038, #049–#051, #083, #107, #108` *(gắn `DATA_GAP_P0` cho rão LMP `750–950 °C`)* |
| **Đợt 5** | `05` | `05_fea_rotordynamics` | **Module FEA Kết cấu** (đĩa/cánh: Burst Speed, Goodman HCF, Campbell EO, solid-cob vs through-bore), chuỗi giãn nở khe hở Lạnh→Nóng, trục rỗng, cân bằng lực dọc trục, ổ bi lai gốm (`dm*N`, `L10`), gối mềm & ISO 1940 | Nhóm `05` (`#022–#026`) + `#007` (kết cấu tr. 74–81), `#039, #085, #087, #089, #107` |
| **Đợt 6** | `06` | `06_inlet_nozzle_control` | Cửa hút S-Duct (`Wellborn`, méo `KD2/DC60`), vòi phụt hội tụ cố định (`choked/unchoked`, đo lực đẩy), quá độ phi tuyến ODE, trễ bơm BLDC (`tau, Td`), FADEC 200 Hz, fail-operational, cảm biến EGT/EMI & khởi động Windmill | Nhóm `06` (`#027–#031, #102–#105`) + Nhóm `07` (`#033–#037`) + `#053, #060, #062, #090, #109` *(**cấm tuyệt đối `#032`**)* |
| **Đợt 7** | `07` | `07_dfam_mfg_qa` | Hợp nhất chi tiết (`AM-PCR`), luật DfAM (`>=45°`, vách tối thiểu, thoát bột), chuỗi dung sai GD&T, quy trình Hybrid LPBF+CNC, biến dạng *Inherent Strain*, cửa sổ IN718 & cổng QA Coupon (SEM Laves/δ + ASTM E21 nóng) | Nhóm `08` (`#038–#045, #106–#111`) + Nhóm `11` (`#073–#084, #117, #118`) + `#007` (NDT/ping-test), `#016, #018, #065, #066, #100, #101` *(tách rạch ròi `SEBM ≠ LPBF`, `MEX/FDM ≠ LPBF`)* |
| **Đợt 8** | `08` | `08_software_arch_llm_mdo` | **Kiến trúc tổng thể Desktop App PySide6**, giao thức Hybrid Local/Remote Worker, tầng Numerical MDO + Surrogate + Cloud LLM Advisor (RAG `fulltext.sqlite`), gộp & kiểm toán chéo toàn hệ thành `master_parameter_graph.yaml` | Nhóm `09` (`#046–#054, #112–#115`) + Nhóm `10` (`#055–#072, #116`) + hợp nhất `schemas/01..07.yaml` |

---

## 3. Quy chuẩn Tên Biến, Trạm Khí động & Đơn vị (Canonical Shared Bus)

### 3.1. Đánh số Trạm chuẩn (khớp 100% `cycle/on_design.py`)
- `0`: Khí quyển tĩnh (`T0_K`, `P0_Pa`, `M0`, `alt_m`)
- `2`: Cửa vào máy nén (`Tt2_K`, `Pt2_Pa`, `pi_inlet`, `rni_inlet`)
- `3`: Cửa ra máy nén / cửa ra khuếch tán (`Tt3_K`, `Pt3_Pa`, `PR_c`, `eta_c_is`)
- `4`: Cửa ra buồng đốt / cửa vào NGV tuốc-bin (`Tt4_K`, `Pt4_Pa`, `A4_ngv_throat_m2`)
- `5`: Cửa ra tuốc-bin / trạm đo EGT tổng (`Tt5_K`, `Pt5_Pa`, `PR_t`, `eta_t_is`)
- `9`: Miệng ra vòi phụt (`T9_K`, `P9_Pa`, `V9_m_s`, `M9`, `A9_geom_m2`, `NPR`)

### 3.2. Quy tắc đặt tên & đơn vị SI
- Tên biến (`name`): chỉ dùng ASCII `^[A-Za-z][A-Za-z0-9_]*$` (không dấu tiếng Việt, không khoảng trắng), có hậu tố đơn vị rõ ràng với đại lượng vật lý (vd `_K`, `_Pa`, `_m`, `_m2`, `_kg_s`, `_rpm`, `_rad_s`, `_N`, `_W`, `_s`, `_deg`, `_pct`, `_MPa`, `_um`, `_J_mm3`, `_kg_N_h`, `_frac`, `_ratio`).
- Đơn vị chuẩn trong `unit` bắt buộc thuộc tập cho phép của `validate_specs.py`:
  - **SI chính:** `K`, `Pa`, `kg/s`, `m`, `m2`, `m3`, `m/s`, `rad/s`, `N`, `N*m`, `W`, `J/kg`, `J/(kg*K)`, `W/(m*K)`, `kg`, `kg*m2`, `kg/m3`, `s`, `Hz`, `N/m`, `1/K`, `kg/(N*h)`.
  - **Kỹ thuật cơ khí / turbomachinery chuẩn hóa (chỉ dùng khi là chuẩn ngành, luôn ghi rõ hệ số đổi về SI trong công thức):** `deg`, `rpm`, `MPa`, `bar`, `mm`, `um`, `ms`, `h`, `pct`, `dimensionless`, `J/mm3`, `in2*rpm2` *(riêng `AnN2`)*, `mm*rpm` *(riêng `dm*N`)*, `lbm/(lbf*h)` *(chỉ dùng cho đối chứng NASA)*, `bool`, `enum`, `string`.
- **Quy tắc bất biến tên biến liên phân hệ:** Mọi biến dùng chung giữa ≥ 2 phân hệ **bắt buộc phải dùng ĐÚNG tên và ĐÚNG đơn vị** trong Bảng Bus dùng chung bên dưới.

### 3.3. Bảng Biến Giao tiếp Dùng chung (Canonical Cross-Subsystem Bus)

| Tên biến chuẩn (`name`) | Đơn vị (`unit`) | Phân hệ chủ sở hữu (`owner_subsystem`) | Các phân hệ tiêu thụ chính | Giá trị Golden `JE-180` |
|---|---|---|---|---:|
| `F_sls_target_N` | `N` | `01_cycle_thermo_cht` | `02`, `04`, `06`, `08` | `800.0` |
| `OD_max_m` | `m` | `01_cycle_thermo_cht` | `02`, `03`, `05`, `07` | `0.220` |
| `alt_m` | `m` | `01_cycle_thermo_cht` | `02`, `03`, `06` | `0.0` |
| `M0` | `dimensionless` | `01_cycle_thermo_cht` | `02`, `06` | `0.0` |
| `mdot_air_kg_s` | `kg/s` | `01_cycle_thermo_cht` | `02`, `03`, `04`, `05`, `06` | `1.3488` |
| `PR_c` | `dimensionless` | `01_cycle_thermo_cht` | `02`, `03`, `05`, `06` | `4.50` |
| `eta_c_is` | `dimensionless` | `02_compressor_diffuser` | `01`, `06` | `0.78` |
| `Tt3_K` | `K` | `01_cycle_thermo_cht` | `02`, `03`, `05`, `07` | `484.55` |
| `Pt3_Pa` | `Pa` | `01_cycle_thermo_cht` | `02`, `03`, `05`, `06` | `451403.0` |
| `combustor_dp_frac` | `dimensionless` | `03_combustor_injection` | `01`, `04`, `06` | `0.050` |
| `combustor_heat_loss_frac` | `dimensionless` | `01_cycle_thermo_cht` | `03`, `04` | `0.030` |
| `secondary_air_bleed_frac` | `dimensionless` | `05_fea_rotordynamics` | `01`, `03`, `04`, `06` | `0.025` |
| `bearing_lube_fuel_frac` | `dimensionless` | `05_fea_rotordynamics` | `01`, `06` | `0.030` |
| `Tt4_K` | `K` | `01_cycle_thermo_cht` | `03`, `04`, `05`, `06` | `1200.0` |
| `Pt4_Pa` | `Pa` | `01_cycle_thermo_cht` | `03`, `04`, `06` | `428833.0` |
| `mdot_fuel_comb_kg_s` | `kg/s` | `01_cycle_thermo_cht` | `03`, `05`, `06` | `0.027545` |
| `eta_t_is` | `dimensionless` | `04_turbine_hot_section` | `01`, `06` | `0.84` |
| `Tt5_K` | `K` | `01_cycle_thermo_cht` | `04`, `06` | `1029.91` |
| `Pt5_Pa` | `Pa` | `01_cycle_thermo_cht` | `04`, `06` | `197977.0` |
| `tsfc_comb_kg_N_h` | `kg/(N*h)` | `01_cycle_thermo_cht` | `08` | `0.12395` |
| `tsfc_total_tank_kg_N_h` | `kg/(N*h)` | `01_cycle_thermo_cht` | `08` | `0.12767` |
| `N_des_rpm` | `rpm` | `02_compressor_diffuser` | `04`, `05`, `06` | `64274.4` |
| `D2_imp_m` | `m` | `02_compressor_diffuser` | `05`, `07` | `0.158` |
| `A4_ngv_throat_m2` | `m2` | `04_turbine_hot_section` | `01`, `06`, `07` | `0.002959` |
| `A9_geom_m2` | `m2` | `01_cycle_thermo_cht` | `06`, `07` | `0.005716` |
| `turbine_AnN2_in2_rpm2` | `in2*rpm2` | `04_turbine_hot_section` | `02`, `05` | `4.2785e+10` |
| `bearing_dmN_mm_rpm` | `mm*rpm` | `05_fea_rotordynamics` | `02`, `04` | `1.9925e+06` |
| `J_rotor_kg_m2` | `kg*m2` | `05_fea_rotordynamics` | `06` | `0.005894` |
| `m_rotor_kg` | `kg` | `05_fea_rotordynamics` | `07`, `08` | `4.352` |
| `stator_thermal_break_m` | `m` | `05_fea_rotordynamics` | `01`, `02`, `07` | `0.0025` |
| `fuel_pump_tau_s` | `s` | `06_inlet_nozzle_control` | `03`, `08` | `0.035` |
| `fuel_pump_dead_time_s` | `s` | `06_inlet_nozzle_control` | `03`, `08` | `0.0` |

---

## 4. Hợp đồng Cấu trúc File Đầu ra (Bắt buộc cho Mọi Đợt `01`–`08`)

### 4.1. File 1 — Đặc tả Markdown (`docs/software_specs/XX_<subsystem>_spec.md`)
Bắt buộc chứa đầy đủ **6 mục đánh số cố định** sau (được `validate_specs.py` kiểm tra tự động):
1. `## 1. Từ điển Thông số & Biên thiết kế`
2. `## 2. Mô hình Vật lý, Công thức & Bằng chứng PDF gốc`
3. `## 3. Ràng buộc Cứng & Cổng Kiểm chứng Tất định (Deterministic Gates)`
4. `## 4. Ma trận Khớp nối Liên phân hệ (Coupling Graph)`
5. `## 5. Lỗ hổng Dữ liệu (DATA_GAP_P0), Ranh giới Ngoại suy & Bẫy lỗi cần chặn`
6. `## 6. Phân vai Numerical Optimizer vs Cloud LLM Advisor & Đối chứng Golden Benchmark JE-180`

### 4.2. File 2 — Lược đồ YAML máy đọc được (`docs/software_specs/schemas/XX_<subsystem>.yaml`)

```yaml
schema_version: "1.0"
pass_id: "01"
subsystem_id: "01_cycle_thermo_cht"
title: "0D Real-Gas Brayton Cycle, Scaling Laws, Internal CHT & Secondary Flow Accounting"
updated_date: "2026-12-09"
status: "VERIFIED_LOCAL_PDF"
primary_categories: ["01"]
secondary_categories: ["08"]

sources_reviewed:
  - id: "001"
    pages_checked: [1, 5, 7]
    png_rendered_pages: []
    verification_level: "TỔNG QUAN"
    role: "Primary"

parameters:
  - name: "PR_c"
    symbol: "PR_c"
    description: "Single-stage compressor total-to-total pressure ratio"
    kind: "design_var"                 # input | design_var | derived | output | constant
    unit: "dimensionless"
    valid_range: [2.0, 6.0]            # [min, max] cho toàn dải 20-2000 N (hoặc null với bool/enum/string)
    je180_golden_value: 4.50           # phải nằm trong valid_range nếu là số
    owner_subsystem: "01_cycle_thermo_cht"
    upstream_from: []
    downstream_to: ["02_compressor_diffuser", "03_combustor_injection", "05_fea_rotordynamics", "06_inlet_nozzle_control"]
    optimization_role: "numerical_optimizer"   # numerical_optimizer | llm_discrete | fixed_requirement | computed_state
    evidence:
      - id: "007"
        pages: [21, 104]
        level: "CFD/FEA + RIG TEST"
        note: "NASA HECC 1-stage achieved PR_TT=4.68 on cold rig (Table 5 p.104)"

equations:
  - id: "EQ-01-01"
    name: "Exact single-shaft work balance"
    formula: "W_t_W * eta_m = W_c_W + P_elec_W"
    variables: ["W_t_W", "eta_m", "W_c_W", "P_elec_W"]
    validity_bounds: "Steady single-shaft turbojet with coaxial PMG load"
    evidence:
      - id: "004"
        pages: [4]
        level: "ENGINE HOT-FIRE + MÔ PHỎNG"
    replaces_buggy_source: "#002 Eq.(12) BWR power-cycle error"

gates:
  - id: "GATE-01-01"
    name: "Shaft work conservation residual"
    expression: "abs(W_t_W * eta_m - (W_c_W + P_elec_W)) / W_c_W < 0.001"
    severity: "HARD_BLOCK"             # HARD_BLOCK | WARNING
    evidence:
      - id: "040"
        pages: [5, 11]
        level: "ENGINE HOT-FIRE"

coupling_loops:
  - id: "L1"
    from_subsystem: "02_compressor_diffuser"
    to_subsystem: "01_cycle_thermo_cht"
    variables: ["eta_c_is"]
    convergence_criterion: "abs(delta_eta_c_is) < 0.002"

pitfalls_and_exclusions:
  - id: "002"
    severity: "PROHIBITED_EQUATIONS"
    detail: "Eq.(8) eta_b in denominator, Eq.(12) BWR bug, Eq.(27) static T9 labeled as EGT"

data_gaps_p0:
  - gap_id: "GAP-P0-OEM12"
    description: "Category 12 OEM Datasheets absent from local library (Kratos TDI-J85, PBS TJ100, EASA.E.098)"
    affected_parameters: ["tsfc_comb_kg_N_h", "OD_max_m"]
    fallback_policy: "Mark [External OEM] / DATA_GAP_P0; never treat as verified local PDF evidence"

ai_optimization_contract:
  numerical_optimizer_vars: ["PR_c", "Tt4_K"]
  llm_discrete_actions:
    - trigger: "Tt3_K > 473.15"
      action: "Switch compressor impeller alloy from Al 2618-T61 to forged Ti-6Al-4V"
      evidence_ids: ["007", "040"]
  prohibited_llm_actions:
    - "Never self-approve Pass/Fail on any deterministic gate (#060 p.3)"
    - "Never compute Cp(T), enthalpy, or cycle matching via LLM text arithmetic"
```

---

## 5. Ràng buộc Kiểm chứng Bắt buộc & Quy tắc Nối tiếp Đợt Kế tiếp

1. **Chặn cứng nguồn lỗi (được `validate_specs.py` tự động ép lỗi):**
   - **`#032`**: Cấm 100% xuất hiện trong `sources_reviewed`, `evidence` hay `llm_discrete_actions` (chỉ được phép nhắc trong `pitfalls_and_exclusions`).
   - **`#099`**: Cấm làm nguồn định cỡ trong `parameters[].evidence` hoặc `gates[].evidence` (chỉ được phép ghi trong `pitfalls_and_exclusions` / `sources_reviewed`).
   - **Kiểm chứng trực tiếp PDF gốc:** Mọi `#ID` và số trang `pages` trong YAML phải tồn tại trong `papers/_research_index/bang-chung.md` và không vượt quá tổng số trang thực của PDF trong `fulltext.sqlite`!
   - **Chống bẫy đơn vị:** Với mọi bài có lỗi font Symbol (`#085, #093, #098`) hoặc trang scan/thiếu OCR (`#009, #013, #038, #084, #106, #107, #108`), bắt buộc ghi rõ `png_rendered_pages` đã xem trực tiếp bằng ảnh PNG khi lấy số liệu từ các trang đó.
2. **Kiểm tra tự động sau mỗi đợt:**
   ```powershell
   & 'C:\Users\PC\scoop\apps\python\3.11.5\python.exe' -X utf8 docs/software_specs/validate_specs.py --pass <XX>
   ```
   *(Phải đạt `exit 0`, `0` errors trước khi kết thúc đợt!)*
3. **Quy tắc Chaining tự động:** Cuối câu trả lời tổng kết của **mỗi đợt `XX` (`01` → `07`)**, agent **BẮT BUỘC** xuất 1 khối code **prompt `/boost` hoàn chỉnh, sẵn sàng copy-paste cho Đợt `XX + 1`** (truyền kèm danh sách các biến giao tiếp & lỗ hổng vừa khóa ở Đợt `XX`, và giữ nguyên yêu cầu xuất tiếp prompt cho đợt sau cho đến Đợt 8).
