# Ứng dụng AI, Machine Learning & LLM trong Nghiên cứu, Tối ưu Hiệu suất và Chế tạo Động cơ Turbojet Cỡ Nhỏ

> **Phạm vi:** Tổng hợp các hướng nghiên cứu mới nhất (2021–2026) ứng dụng **AI, Deep Learning, Generative Diffusion, Physics-Informed Neural Networks (PINNs), Reinforcement Learning (RL) và Large Language Models (LLM / Multi-Agent Systems)** vào:
> 1. Nâng cao hiệu suất khí động, chu trình nhiệt động & buồng đốt cho máy nén ly tâm, tuốc-bin, động cơ turbojet nhỏ.
> 2. Tự động hóa quy trình **CAD → DFM/DfAM → CFD → Tối ưu hóa đa ngành (MDO)**.
> 3. Tối ưu hóa chế tạo **in 3D kim loại (LPBF/SLM)**, giảm phế phẩm, kiểm soát khuyết tật siêu hợp kim (Inconel, MAR-M247) và nâng cao sản lượng.
>
> **Thư viện cục bộ đã tải riêng cho chuyên đề này:** **39 / 39 tệp PDF hợp lệ** (290,21 MB) chia vào 3 thư mục chuyên đề: [`papers/09_ai_turbomachinery_performance/`](../papers/09_ai_turbomachinery_performance/), [`papers/10_llm_agents_cad_cfd_mdo/`](../papers/10_llm_agents_cad_cfd_mdo/), [`papers/11_ai_llm_am_process_quality/`](../papers/11_ai_llm_am_process_quality/) và tra cứu theo bằng chứng tại [`papers/_research_index/bang-chung.md`](../papers/_research_index/bang-chung.md).

---

## 1. Bức tranh toàn cảnh: AI & LLM đang thay đổi thiết kế & chế tạo động cơ phản lực như thế nào?

Với động cơ turbojet 1 trục cỡ nhỏ theo hướng **giảm chi tiết — in 3D kim loại — tăng sản lượng**, nút thắt cổ chai lớn nhất không còn chỉ nằm ở lý thuyết nhiệt động cơ bản, mà nằm ở **3 điểm nghẽn**:
1. **Chi phí thời gian & nhân lực chuyên gia cho vòng lặp CAD ↔ CFD ↔ FEA ↔ DFM** (thiết lập lưới, tinh chỉnh biên dạng cánh máy nén/tuốc-bin, kiểm tra ứng suất nhiệt, sửa thiết kế để in được không cần support).
2. **Đánh đổi phức tạp giữa khí động (hiệu suất/lực đẩy) và khả năng chế tạo (in 3D / đúc liền khối):** cánh/buồng đốt tối ưu khí động thường có góc treo (*overhang*) khó in hoặc tích tụ ứng suất dư gây nứt/cong vênh.
3. **Tỷ lệ phế phẩm khi in 3D kim loại siêu hợp kim (LPBF/SLM):** lỗ rỗng (*lack-of-fusion / keyhole porosity*), bắn tóe (*spatter*), nứt nhiệt (*hot cracking*) trên Inconel 718 / MAR-M247 làm tăng giá thành và kéo dài thời gian kiểm định.

Các công trình nghiên cứu 2024–2026 đã hình thành **5 trụ cột ứng dụng AI/LLM** giải quyết trực tiếp 3 điểm nghẽn này:

---

## 2. Năm trụ cột ứng dụng AI & LLM (kèm tài liệu đã tải & DOI)

### Trụ cột A — LLM Agents tự động hóa mô phỏng CFD, Khám phá mô hình rối & Phân tích chu trình khí động
Thay vì kỹ sư phải viết tay hàng chục file cấu hình OpenFOAM, chia lưới và sửa lỗi phân kỳ thủ công, các hệ thống **LLM Multi-Agent (ReAct + RAG + Reflection)** đang tự động hóa trọn gói vòng lặp CFD và phân tích luồng khí động cơ tuốc-bin:
- **ChatCFD (`A01`, arXiv:2506.02019)** & **Foam-Agent 2.0 (`A02`, arXiv:2509.18178)** & **OpenFOAMGPT (`A09`, DOI `10.1063/5.0257555`):** Tự động chuyển yêu cầu ngôn ngữ tự nhiên / bản vẽ / phương trình thành ca mô phỏng OpenFOAM hoàn chỉnh (sinh lưới Gmsh, chọn solver nén được/không nén được, sửa lỗi hội tụ tự động và kiểm tra độ trung thực vật lý *physical fidelity*).
- **OptMetaOpenFOAM (`A04`, arXiv:2503.01273)** & **CFD Forge (`A06`, arXiv:2610.14104):** Nối trực tiếp vòng lặp CFD với **phân tích độ nhạy & tối ưu tham số** dưới ràng buộc vật lý.
- **LLM phát triển mô hình rối cho dòng quay / chênh áp ngược (`A07`, arXiv:2505.01681):** Dùng mô hình suy luận (*DeepSeek-R1*) đề xuất và hiệu chỉnh phương trình rối vùng sát thành — cực kỳ liên quan tới dòng chảy phức tạp trong máy nén ly tâm và bộ khuếch tán cỡ nhỏ.
- **LLM Agent cho Phân tích đường khí động cơ tuốc-bin khí (`A08`, arXiv:2406.07572):** Kết hợp LLM theo mẫu ReAct với công cụ nhiệt động học để tính chu trình (*gas path analysis*), đánh giá suy giảm hiệu suất và chẩn đoán lỗi từng cụm máy nén/tuốc-bin.

### Trụ cột B — LLM Agents cho Thiết kế đa ngành (MDO), CAD tham số & Tái thiết kế tối ưu chế tạo (DFM/DfAM)
Đây là mảng **trùng khớp trực tiếp nhất** với nhu cầu đơn giản hóa chi tiết và tăng sản lượng:
- **MDO Agent điều khiển bởi LLM cho cánh tuốc-bin khí (`B01`, arXiv:2511.17511):** Kết nối yêu cầu kỹ thuật bằng ngôn ngữ tự nhiên → sinh mô hình CAD 3D tham số → gọi tự động bộ giải FEA/CFD → tối ưu đa ngành (đã kiểm chứng trực tiếp trên **cánh tuốc-bin khí — gas-turbine blades**!).
- **LLM-Aided DFM Redesign (`B02`, arXiv:2609.05559):** Hệ thống đa tác tử gồm *DFM Reviewer* (phát hiện điểm khó gia công/chế tạo) + *CAD Modifier* (tự sửa mã **CadQuery** tạo lại hình học 3D) kèm vòng kiểm tra thị giác bảo toàn đúng ý đồ thiết kế.
- **Design-to-Plan (`B03`, arXiv:2608.24039):** Tự động lập quy trình công nghệ chế tạo (*process planning*, chọn máy/dao/thứ tự nguyên công) từ mô hình CAD 3D và bản vẽ kỹ thuật 2D.
- **CAD-Llama (`B07`, CVPR 2025, DOI `10.1109/cvpr52734.2025.01730`)** & **Aerospace Geometric Visual Code Completion (`B04`, arXiv:2606.16806):** Huấn luyện LLM sinh chuỗi lệnh dựng hình 3D tham số có cấu trúc cho hình học hàng không.
- **Khảo sát tổng thể:** `B05` (*LLMs for CAD: A Survey*, arXiv:2505.08137) và `B06` (*Large Language Models for Manufacturing*, arXiv:2410.21418).

### Trụ cột C — LLM & Agentic AI tối ưu hóa in 3D kim loại (LPBF/SLM) & kiểm soát khuyết tật
Khi in 3D kim loại cụm buồng đốt, vỏ tích hợp diffuser hoặc cánh tuốc-bin, AI/LLM giúp rút ngắn hàng tháng dò tham số thực nghiệm (*trial-and-error*):
- **AgentAM (`C01`, arXiv:2611.05171):** Kết hợp **LLM Agent + giao thức MCP + mô hình đại diện (surrogate) huấn luyện từ CFD bể nóng chảy** để tối ưu công suất laser & tốc độ quét (*P–V window*), dự đoán bắn tóe (*spatter*) và tránh các vùng khuyết tật (*keyhole, lack of fusion, balling*) có dự phòng sai lệch quy trình (margin-aware optimization → **tăng tỷ lệ đạt chuẩn/yield**!).
- **AdditiveLLM (`C02`, arXiv:2501.17784)** & **Domain-Adapted AM LLMs / AdditiveLLM2 (`C03`, arXiv:2603.22017):** Tinh chỉnh LLM đa phương thức để dự đoán trực tiếp khuyết tật in 3D kim loại từ thông số quy trình và dữ liệu cảm biến.
- **AMGPT (`C04`, CMU, arXiv:2406.00031)** & **Metal AM Knowledge Graph LLM (`C05`, arXiv:2505.20308)** & **Explainable Defect Mitigation LPBF (`C06`, arXiv:2605.01100):** Truy vấn RAG/đồ thị tri thức về mối quan hệ *Hợp kim – Tham số in – Vi cấu trúc – Luật DfAM* và giải thích nguyên nhân + biện pháp khắc phục lỗi in.
- **LLM-ADAM (`C07`, arXiv:2605.03328):** Agent phát hiện bất thường **ngay trước khi in (*pre-print anomaly detection*)** để tránh in hỏng các chi tiết siêu hợp kim đắt tiền.
- *(Tải thủ công rất đáng chú ý: **LLM-3D Print**, Elsevier Additive Manufacturing 2025, DOI `10.1016/j.addma.2025.105027` — dùng LLM giám sát và điều khiển vòng kín quá trình in 3D!)*

### Trụ cột D — Generative AI (Diffusion), PINNs & Multi-Fidelity Surrogates tối ưu hiệu suất Máy nén, Tuốc-bin & Buồng đốt
Đây là mũi nhọn giúp **tăng hiệu suất nén/giãn nở và lực đẩy** trên cùng kích thước nhỏ gọn hoặc **giảm số lần chạy CFD 3D từ hàng nghìn xuống vài chục lần**:
- **Mô hình Khuếch tán Sinh hình 3D cho Máy nén ly tâm (`D01`, arXiv:2607.27093 — 2026):** Bước ngoặt *Inverse Design* — dùng **Generative Diffusion Model** mã hóa trực tiếp hình học 3D của máy nén ly tâm (*centrifugal compressor*) để sinh biên dạng cánh mới đạt hiệu suất và tỷ số áp suất mục tiêu!
- **Tối ưu cánh máy nén ly tâm bằng ML (`D02`, JGPPS, DOI `10.33737/jgpps/150663`)** & **Kết hợp mô hình nhiệt động học + Active ML (`D03`, arXiv:2309.02818):** Giảm mạnh lượng mẫu CFD cần thiết khi thiết kế máy nén ly tâm.
- **PINNs tối ưu cánh tuốc-bin (`D04`, arXiv:2611.05691 — 2026)** & **Thiết kế ngược xác suất cánh tuốc-bin (`D06`, arXiv:2108.10163):** Nhúng trực tiếp phương trình bảo toàn vật lý vào mạng nơ-ron (PINNs) để dự đoán phân bố áp suất và tối ưu biên dạng cánh tuốc-bin nhanh gấp hàng trăm lần CFD truyền thống. *(Xem thêm bài micro-turbine 3 mm dùng PINN + Active Learning cần tải thủ công: DOI `10.3390/aerospace13040331`).*
- **Multi-Fidelity Surrogate (`D05`, arXiv:2609.11111):** Kết hợp dữ liệu 1D/CFD lưới thô (rẻ) với số ít mô phỏng CFD 3D lưới mịn (đắt) để tối ưu toàn cục cánh turbomachinery.
- **Reinforcement Learning cho Buồng đốt nhiên liệu lỏng (`D07`, arXiv:2607.19281):** Dự đoán giới hạn tắt lửa nghèo nhiên liệu (*lean blowout — LBO*), đặc biệt hữu ích khi tối ưu độ ổn định cháy ở độ cao lớn cho buồng đốt cỡ nhỏ.

### Trụ cột E — Deep Learning, Digital Twin & Topology Optimization hướng sản xuất hàng loạt (Yield & Producibility)
- **PATO — Topology Optimization nhận thức khả năng in 3D kim loại (`E01`, arXiv:2112.04552):** Đưa mạng Deep Learning (Attention U-Net) dự đoán cong vênh và ứng suất dư LPBF vào **ngay bên trong vòng lặp tối ưu topo** → sinh ra vỏ/giá đỡ/khung động cơ siêu nhẹ nhưng **in không nứt, không méo**.
- **MeltpoolNet (`E02`, arXiv:2201.11662)**, **Physics-Based ML Digital Twin cho LPBF (`E03`, arXiv:2311.07821)**, **PIML mô phỏng vi cấu trúc kim loại in 3D (`E04`, arXiv:2505.01424)** & **NASA In-Situ Deep Learning cho LPBF (`E05`, NASA `20200004310`):** Dự đoán hình học bể nóng chảy, vi cấu trúc hạt và phát hiện lỗi trực tiếp trong lúc laser đang quét từng lớp bột.

---

## 3. Quy trình R&D đề xuất: "AI/LLM-Augmented Small Turbojet Pipeline"

Bạn hoàn toàn có thể áp dụng ngay kiến trúc vòng lặp sau cho dự án nghiên cứu động cơ turbojet 1 trục cỡ nhỏ bằng chính các công cụ mã nguồn mở + tư duy từ các paper trên:

```mermaid
flowchart TD
    A["1. Mục tiêu nhiệm vụ (Lực đẩy 100-270 lbf, đường kính, TSFC chấp nhận, tuổi thọ ngắn)"] --> B["2. LLM + Công cụ 0D/1D (pyCycle / GasTurb / Galvas & Glassman) -> Tỷ số nén PR, lưu lượng, RPM"]
    B --> C["3. Generative AI / CAD Agent (CadQuery / ParaBlade / Diffusion) -> Hình học 3D máy nén, buồng đốt, tuốc-bin"]
    C --> D["4. DFM / DfAM Reviewer Agent (Kiểm tra góc overhang, hợp nhất chi tiết in 3D, số lượng linh kiện)"]
    D --> E["5. CFD & FEA Agent (OpenFOAM / Foam-Agent / CalculiX / Surrogate PINN) -> Hiệu suất, Surge Margin, Ứng suất nhiệt"]
    E -- "Chưa đạt lực đẩy / ứng suất / quá nhiều chi tiết" --> C
    E -- "Đạt yêu cầu thiết kế" --> F["6. LPBF Process Agent (AgentAM / MeltpoolNet / PATO) -> Tối ưu Laser P-V, giảm cong vênh & phế phẩm"]
    F --> G["7. Chế tạo thử & Digital Twin (Chạy thử nghiệm, cập nhật mô hình ML/FADEC)"]
```

---

## 4. Lưu ý kỹ thuật quan trọng (Thực tế vs. Thổi phồng)

1. **LLM KHÔNG thay thế được bộ giải vật lý (CFD/FEA/nhiệt động):** Nếu hỏi thẳng LLM các con số như hiệu suất máy nén hay ứng suất ly tâm đĩa tuốc-bin, LLM dễ bịa số (*hallucination*). Cách dùng đúng trong mọi bài báo uy tín (ChatCFD, Foam-Agent, MDO Agent, AgentAM, ReAct Gas Path) là **LLM làm bộ não điều phối (Orchestrator / Reasoning + Code/Tool Calling)**, còn tính toán thật phải chạy qua **solver vật lý chuẩn** (pyCycle, OpenFOAM, SU2, CalculiX, ROSS) hoặc **mô hình đại diện ML/PINN đã được kiểm chứng trên dữ liệu CFD/thực nghiệm**.
2. **Giá trị lớn nhất của AI/LLM cho mục tiêu "giảm chi tiết — nâng sản lượng" nằm ở 3 chỗ:**
   - **Tự động hóa vòng lặp DFM/DfAM + Part Consolidation** (giảm thời gian từ bản vẽ đến chi tiết in được từ vài tháng xuống vài ngày).
   - **Multi-Fidelity Surrogate / Diffusion / PINNs** giúp quét hàng nghìn phương án hình học máy nén ly tâm & buồng đốt mà không cần cụm siêu máy tính khổng lồ.
   - **Giảm phế phẩm & thời gian dò tham số in 3D kim loại (LPBF)** trên siêu hợp kim (Inconel 718 / MAR-M247) bằng surrogate + giám sát bể nóng chảy (in-situ ML).
