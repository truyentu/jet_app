"""Cloud & Local LLM Advisor Dock Widget with 100% Local SQLite RAG, What-If Preview, Tool Trace & HITL Guard.

Enforces GATE-08-07, GATE-08-08, GATE-08-09 in the native PySide6 Desktop UI:
  - Displays hard-locked governance strip (100% Local RAG, 0 Web Search, #032/#099 Blocked,
    CAD/STEP/STL/G-code Upload Blocked, Exclusive Python AST Gate Veto).
  - Supports `disabled_offline_deterministic`, `google_gemini_api`, `openai_api`,
    `anthropic_claude_api`, and `openai_compatible_local` (DeepSeek / Ollama / vLLM / LM Studio)
    — shows only non-secret key-source telemetry from OS env / Windows keyring / localhost.
  - Renders structured auditable `ToolTraceStep` rows in the **Tool Trace** sub-tab.
  - Surfaces all 63 discrete LLM actions (`ACT-01-01..ACT-08-10`) and ranked 1-Click Gate Fixer
    candidates as explicit `PENDING_HITL` Diff Cards with live `FastMDAPipeline` What-If previews
    requiring a human engineer click on **Approve & Apply (HITL)** or **Reject**.
"""

from __future__ import annotations

from typing import Dict, List, Mapping, Optional, Sequence, Tuple

from PySide6 import QtCore, QtGui, QtWidgets

from turbojet_studio.core.master_graph_loader import SUBSYSTEM_IDS
from turbojet_studio.llm.cloud_advisor import APIKeyStatus, AdvisorResponse, VALID_LLM_PROVIDERS
from turbojet_studio.llm.gate_fixer import ToolTraceStep
from turbojet_studio.llm.hitl_diff_guard import DiscreteActionSpec, HITLDiffCard
from turbojet_studio.ui.theme import DEFAULT_THEME, get_palette


class LLMAdvisorWidget(QtWidgets.QWidget):
    """Inner engineering panel for Local-RAG Cloud LLM Advisor & HITL Diff Cards."""

    query_requested = QtCore.Signal(str, str, str)        # (query_text, provider, subsystem_or_empty)
    propose_action_requested = QtCore.Signal(str)         # action_id
    hitl_approve_requested = QtCore.Signal(str, str, str) # (card_id, engineer_id, decision_note)
    hitl_reject_requested = QtCore.Signal(str, str, str)  # (card_id, engineer_id, decision_note)
    provider_changed = QtCore.Signal(str)                 # provider

    def __init__(
        self,
        *,
        catalog: Sequence[DiscreteActionSpec] = (),
        parent: Optional[QtWidgets.QWidget] = None,
    ) -> None:
        super().__init__(parent)
        self._catalog: Tuple[DiscreteActionSpec, ...] = tuple(catalog)
        self._cards_by_id: Dict[str, HITLDiffCard] = {}
        self._candidate_card_ids: Tuple[str, ...] = ()
        self._active_card_id: Optional[str] = None
        self._last_response: Optional[AdvisorResponse] = None
        self._busy = False
        self._theme_name: str = DEFAULT_THEME
        self._last_key_status: Optional[APIKeyStatus] = None
        self._build_ui()
        self.apply_theme(DEFAULT_THEME)

    def _build_ui(self) -> None:
        root = QtWidgets.QVBoxLayout(self)
        root.setContentsMargins(6, 6, 6, 6)
        root.setSpacing(6)

        # --- Immutable Governance Strip (GATE-08-07/08/09) ---
        self._gov_banner = QtWidgets.QLabel(
            "LOCKED: 100% Local SQLite RAG (0 Web) | #032/#099 Blocked | "
            "No CAD/STL/G-code Upload | Python AST Gate Veto Only"
        )
        self._gov_banner.setWordWrap(True)
        self._gov_banner.setSizePolicy(
            QtWidgets.QSizePolicy.Policy.Ignored,
            QtWidgets.QSizePolicy.Policy.Preferred,
        )
        self._gov_banner.setToolTip(self._gov_banner.text())
        self._gov_banner.setStyleSheet(
            "background-color: #172554; color: #bfdbfe; border: 1px solid #3b82f6; "
            "border-radius: 4px; padding: 4px 6px; font-size: 10px; font-weight: 700;"
        )
        root.addWidget(self._gov_banner)

        # --- Provider & Key Status Row ---
        prov_row = QtWidgets.QHBoxLayout()
        prov_row.setSpacing(4)

        prov_lbl = QtWidgets.QLabel("Provider:")
        prov_lbl.setStyleSheet("font-weight: 600; font-size: 11px;")
        prov_row.addWidget(prov_lbl)

        self._provider_combo = QtWidgets.QComboBox(self)
        self._provider_combo.setObjectName("LLMProviderCombo")
        self._provider_combo.setSizeAdjustPolicy(
            QtWidgets.QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon
        )
        self._provider_combo.setMinimumContentsLength(8)
        self._provider_combo.addItems(list(VALID_LLM_PROVIDERS))
        self._provider_combo.setCurrentText("disabled_offline_deterministic")
        self._provider_combo.currentTextChanged.connect(self.provider_changed.emit)
        prov_row.addWidget(self._provider_combo, stretch=1)

        self._key_status_lbl = QtWidgets.QLabel("OFFLINE")
        self._key_status_lbl.setStyleSheet(
            "background-color: #064e3b; color: #a7f3d0; border: 1px solid #10b981; "
            "border-radius: 3px; padding: 2px 6px; font-size: 10px; font-weight: 700;"
        )
        prov_row.addWidget(self._key_status_lbl)
        root.addLayout(prov_row)

        # --- Subsystem Ontology Filter & Prompt Row ---
        sub_row = QtWidgets.QHBoxLayout()
        sub_row.setSpacing(4)
        self._sub_lbl = QtWidgets.QLabel("Ontology:")
        sub_row.addWidget(self._sub_lbl)

        self._subsystem_combo = QtWidgets.QComboBox(self)
        self._subsystem_combo.setSizeAdjustPolicy(
            QtWidgets.QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon
        )
        self._subsystem_combo.setMinimumContentsLength(8)
        self._subsystem_combo.addItem("ALL (01..08)", "")
        for sid in SUBSYSTEM_IDS:
            self._subsystem_combo.addItem(sid, sid)
        sub_row.addWidget(self._subsystem_combo, stretch=1)
        root.addLayout(sub_row)

        self._query_edit = QtWidgets.QLineEdit(self)
        self._query_edit.setObjectName("LLMQueryInput")
        self._query_edit.setPlaceholderText("Ask Local-RAG Advisor (e.g., compressor tip clearance, IN713C, surge margin)...")
        self._query_edit.returnPressed.connect(self._on_ask_clicked)
        root.addWidget(self._query_edit)

        btn_row = QtWidgets.QHBoxLayout()
        btn_row.setSpacing(4)
        self._ask_btn = QtWidgets.QPushButton("Ask RAG Advisor", self)
        self._ask_btn.setObjectName("LLMAskBtn")
        self._ask_btn.setStyleSheet(
            "QPushButton { background-color: #2563eb; color: #ffffff; border: none; font-weight: 700; padding: 4px 8px; border-radius: 5px; }"
            "QPushButton:hover { background-color: #1d4ed8; }"
            "QPushButton:disabled { background-color: #94a3b8; color: #f1f5f9; }"
        )
        self._ask_btn.clicked.connect(self._on_ask_clicked)
        btn_row.addWidget(self._ask_btn, stretch=1)

        self._diag_btn = QtWidgets.QPushButton("Diagnose", self)
        self._diag_btn.setObjectName("LLMDiagnoseBtn")
        self._diag_btn.setToolTip("Run quick 100% Local-RAG state diagnostic")
        self._diag_btn.clicked.connect(self._on_diagnose_clicked)
        btn_row.addWidget(self._diag_btn)
        root.addLayout(btn_row)

        # --- Telemetry Summary Label ---
        self._telemetry_lbl = QtWidgets.QLabel("RAG SHA-256: 100.0% | Grounding: --% | Vetoes: 0")
        self._telemetry_lbl.setSizePolicy(
            QtWidgets.QSizePolicy.Policy.Ignored,
            QtWidgets.QSizePolicy.Policy.Preferred,
        )
        self._telemetry_lbl.setToolTip(self._telemetry_lbl.text())
        self._telemetry_lbl.setStyleSheet("font-size: 10px; color: #94a3b8; font-weight: 600;")
        root.addWidget(self._telemetry_lbl)

        # --- Tabbed Output Viewer: Grounded Diagnosis & Citations + Auditable Tool Trace ---
        self._output_tabs = QtWidgets.QTabWidget(self)
        self._output_tabs.setObjectName("LLMOutputTabs")

        self._response_view = QtWidgets.QPlainTextEdit(self._output_tabs)
        self._response_view.setObjectName("LLMResponseView")
        self._response_view.setReadOnly(True)
        self._response_view.setMinimumHeight(76)
        self._response_view.setPlaceholderText(
            "Grounded local-RAG engineering diagnosis, [#ID, p.N] citations, and Reviewer veto notices appear here."
        )
        self._output_tabs.addTab(self._response_view, "Diagnosis && Citations")

        self._trace_table = QtWidgets.QTableWidget(0, 5, self._output_tabs)
        self._trace_table.setObjectName("LLMToolTraceTable")
        self._trace_table.setHorizontalHeaderLabels(["#", "Tool", "Args", "Result", "ms"])
        self._trace_table.verticalHeader().setVisible(False)
        self._trace_table.verticalHeader().setDefaultSectionSize(21)
        self._trace_table.setAlternatingRowColors(True)
        self._trace_table.setEditTriggers(QtWidgets.QAbstractItemView.EditTrigger.NoEditTriggers)
        self._trace_table.setSelectionBehavior(QtWidgets.QAbstractItemView.SelectionBehavior.SelectRows)
        self._trace_table.horizontalHeader().setStretchLastSection(False)
        self._trace_table.horizontalHeader().setSectionResizeMode(3, QtWidgets.QHeaderView.ResizeMode.Stretch)
        self._trace_table.setColumnWidth(0, 22)
        self._trace_table.setColumnWidth(1, 96)
        self._trace_table.setColumnWidth(2, 74)
        self._trace_table.setColumnWidth(4, 38)
        self._output_tabs.addTab(self._trace_table, "Tool Trace (0)")

        root.addWidget(self._output_tabs, stretch=1)

        # --- HITL Diff Card Governance Box (63 Discrete Actions + Ranked What-If Candidates) ---
        hitl_box = QtWidgets.QGroupBox(f"HITL Diff Card Guard ({len(self._catalog)} Discrete Actions)", self)
        self._hitl_box = hitl_box
        hitl_layout = QtWidgets.QVBoxLayout(hitl_box)
        hitl_layout.setContentsMargins(6, 6, 6, 6)
        hitl_layout.setSpacing(5)

        act_row = QtWidgets.QHBoxLayout()
        act_row.setSpacing(4)
        self._action_combo = QtWidgets.QComboBox(hitl_box)
        self._action_combo.setObjectName("HITLActionCombo")
        self._action_combo.setSizeAdjustPolicy(
            QtWidgets.QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon
        )
        self._action_combo.setMinimumContentsLength(8)
        self._populate_action_combo(self._catalog)
        act_row.addWidget(self._action_combo, stretch=1)

        self._propose_btn = QtWidgets.QPushButton("Propose", hitl_box)
        self._propose_btn.setObjectName("HITLProposeBtn")
        self._propose_btn.setToolTip("Propose selected discrete action as a PENDING_HITL Diff Card with What-If preview")
        self._propose_btn.clicked.connect(self._on_propose_clicked)
        act_row.addWidget(self._propose_btn)
        hitl_layout.addLayout(act_row)

        # Multi-candidate What-If switcher (shown when 1-Click Gate Fixer proposes 2+ ranked cards)
        self._cand_row_widget = QtWidgets.QWidget(hitl_box)
        cand_row = QtWidgets.QHBoxLayout(self._cand_row_widget)
        cand_row.setContentsMargins(0, 0, 0, 0)
        cand_row.setSpacing(4)
        cand_lbl = QtWidgets.QLabel("Ranked:", self._cand_row_widget)
        cand_lbl.setStyleSheet("font-size: 10.5px; font-weight: 600;")
        cand_row.addWidget(cand_lbl)
        self._cand_combo = QtWidgets.QComboBox(self._cand_row_widget)
        self._cand_combo.setObjectName("HITLCandidateCombo")
        self._cand_combo.setSizeAdjustPolicy(
            QtWidgets.QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon
        )
        self._cand_combo.setMinimumContentsLength(8)
        self._cand_combo.currentIndexChanged.connect(self._on_candidate_selected)
        cand_row.addWidget(self._cand_combo, stretch=1)
        self._cand_row_widget.setVisible(False)
        hitl_layout.addWidget(self._cand_row_widget)

        self._card_header_lbl = QtWidgets.QLabel("No pending HITL Diff Card.")
        self._card_header_lbl.setWordWrap(True)
        self._card_header_lbl.setSizePolicy(
            QtWidgets.QSizePolicy.Policy.Ignored,
            QtWidgets.QSizePolicy.Policy.Preferred,
        )
        self._card_header_lbl.setStyleSheet("font-size: 11px; color: #fde68a; font-weight: 600;")
        hitl_layout.addWidget(self._card_header_lbl)

        self._what_if_lbl = QtWidgets.QLabel("")
        self._what_if_lbl.setObjectName("HITLWhatIfPreviewLbl")
        self._what_if_lbl.setWordWrap(True)
        self._what_if_lbl.setSizePolicy(
            QtWidgets.QSizePolicy.Policy.Ignored,
            QtWidgets.QSizePolicy.Policy.Preferred,
        )
        self._what_if_lbl.setToolTip(
            "Live Before -> After physics preview verified by deterministic FastMDAPipeline + ASTGateEngine (zero LLM arithmetic)."
        )
        self._what_if_lbl.setVisible(False)
        hitl_layout.addWidget(self._what_if_lbl)

        self._diff_table = QtWidgets.QTableWidget(0, 4, hitl_box)
        self._diff_table.setObjectName("HITLDiffTable")
        self._diff_table.setHorizontalHeaderLabels(["Parameter", "Old", "New", "Unit"])
        self._diff_table.verticalHeader().setVisible(False)
        self._diff_table.verticalHeader().setDefaultSectionSize(22)
        self._diff_table.setEditTriggers(QtWidgets.QAbstractItemView.EditTrigger.NoEditTriggers)
        self._diff_table.horizontalHeader().setStretchLastSection(True)
        self._diff_table.setMinimumHeight(54)
        self._diff_table.setMaximumHeight(88)
        hitl_layout.addWidget(self._diff_table)

        signoff_row = QtWidgets.QHBoxLayout()
        signoff_row.setSpacing(4)
        self._engineer_id_edit = QtWidgets.QLineEdit("lead_engineer", hitl_box)
        self._engineer_id_edit.setObjectName("HITLEngineerIdInput")
        self._engineer_id_edit.setPlaceholderText("Engineer ID")
        self._engineer_id_edit.setMaximumWidth(110)
        signoff_row.addWidget(self._engineer_id_edit)

        self._note_edit = QtWidgets.QLineEdit(hitl_box)
        self._note_edit.setPlaceholderText("Engineer HITL sign-off note...")
        signoff_row.addWidget(self._note_edit, stretch=1)
        hitl_layout.addLayout(signoff_row)

        hitl_btn_row = QtWidgets.QHBoxLayout()
        hitl_btn_row.setSpacing(6)
        self._approve_btn = QtWidgets.QPushButton("Approve && Apply (HITL)", hitl_box)
        self._approve_btn.setObjectName("HITLApproveBtn")
        self._approve_btn.setEnabled(False)
        self._approve_btn.setStyleSheet(
            "QPushButton { background-color: #16a34a; color: #ffffff; border: none; font-weight: 700; padding: 5px 8px; border-radius: 5px; }"
            "QPushButton:hover { background-color: #15803d; }"
            "QPushButton:disabled { background-color: #cbd5e1; color: #64748b; }"
        )
        self._approve_btn.clicked.connect(self._on_approve_clicked)
        hitl_btn_row.addWidget(self._approve_btn, stretch=1)

        self._reject_btn = QtWidgets.QPushButton("Reject", hitl_box)
        self._reject_btn.setObjectName("HITLRejectBtn")
        self._reject_btn.setEnabled(False)
        self._reject_btn.setStyleSheet(
            "QPushButton { background-color: #dc2626; color: #ffffff; border: none; font-weight: 700; padding: 5px 8px; border-radius: 5px; }"
            "QPushButton:hover { background-color: #b91c1c; }"
            "QPushButton:disabled { background-color: #cbd5e1; color: #64748b; }"
        )
        self._reject_btn.clicked.connect(self._on_reject_clicked)
        hitl_btn_row.addWidget(self._reject_btn)
        hitl_layout.addLayout(hitl_btn_row)

        root.addWidget(hitl_box, stretch=1)

    def _populate_action_combo(self, catalog: Sequence[DiscreteActionSpec]) -> None:
        self._action_combo.clear()
        for act in catalog:
            tag = "*" if act.default_patch else ""
            label = f"{act.action_id}{tag} [{act.subsystem_id[:2]}] {act.action_text[:48]}"
            self._action_combo.addItem(label, act.action_id)

    def set_catalog(self, catalog: Sequence[DiscreteActionSpec]) -> None:
        self._catalog = tuple(catalog)
        self._hitl_box.setTitle(f"HITL Diff Card Guard ({len(self._catalog)} Discrete Actions)")
        self._populate_action_combo(self._catalog)

    @property
    def selected_provider(self) -> str:
        return self._provider_combo.currentText()

    @property
    def active_card_id(self) -> Optional[str]:
        return self._active_card_id

    @property
    def active_card(self) -> Optional[HITLDiffCard]:
        if self._active_card_id is None:
            return None
        return self._cards_by_id.get(self._active_card_id)

    @property
    def last_response(self) -> Optional[AdvisorResponse]:
        return self._last_response

    @property
    def engineer_id_edit(self) -> QtWidgets.QLineEdit:
        return self._engineer_id_edit

    @property
    def output_tabs(self) -> QtWidgets.QTabWidget:
        return self._output_tabs

    @property
    def tool_trace_table(self) -> QtWidgets.QTableWidget:
        return self._trace_table

    @property
    def what_if_preview_label(self) -> QtWidgets.QLabel:
        return self._what_if_lbl

    @property
    def candidate_combo(self) -> QtWidgets.QComboBox:
        return self._cand_combo

    def set_provider(self, provider: str) -> None:
        if provider in VALID_LLM_PROVIDERS:
            self._provider_combo.setCurrentText(provider)

    def apply_theme(self, theme_name: str) -> None:
        self._theme_name = theme_name
        pal = get_palette(theme_name)
        self._gov_banner.setStyleSheet(
            f"background-color: {pal.accent_blue_soft_bg}; color: {pal.accent_blue_soft_fg}; "
            f"border: 1px solid {pal.accent_blue}; border-radius: 5px; padding: 4px 6px; "
            "font-size: 10px; font-weight: 700;"
        )
        self._sub_lbl.setStyleSheet(f"font-size: 11px; color: {pal.text_secondary};")
        self._telemetry_lbl.setStyleSheet(f"font-size: 10px; color: {pal.text_muted}; font-weight: 600;")
        if self._active_card_id is None:
            self._card_header_lbl.setStyleSheet(f"font-size: 11px; color: {pal.text_secondary}; font-weight: 600;")
        else:
            card = self._cards_by_id.get(self._active_card_id)
            if card is not None:
                self.display_diff_card(card)
        if self._last_response is not None and self._last_response.tool_trace:
            self._populate_tool_trace(self._last_response.tool_trace)
        if self._last_key_status is not None:
            self.update_key_status(self._last_key_status)

    def update_key_status(self, status: APIKeyStatus) -> None:
        self._last_key_status = status
        pal = get_palette(self._theme_name)
        if status.provider == "disabled_offline_deterministic":
            self._key_status_lbl.setText("OFFLINE")
            self._key_status_lbl.setToolTip("100% Offline Deterministic Local-RAG Mode (no API key needed)")
            self._key_status_lbl.setStyleSheet(
                f"background-color: {pal.pass_bg}; color: {pal.pass_fg}; border: 1px solid {pal.pass_border}; "
                "border-radius: 4px; padding: 2px 6px; font-size: 10px; font-weight: 700;"
            )
        elif status.available:
            src_map = {
                "os_env": "ENV",
                "windows_keyring": "KEYRING",
                "mock_transport": "MOCK",
                "local_endpoint": "LOCAL",
            }
            src_lbl = src_map.get(status.source, status.source.upper())
            if status.source == "local_endpoint":
                self._key_status_lbl.setText(src_lbl)
                self._key_status_lbl.setToolTip("Local OpenAI-compatible endpoint (Ollama/vLLM/LM Studio on localhost)")
                self._key_status_lbl.setStyleSheet(
                    f"background-color: {pal.pass_bg}; color: {pal.pass_fg}; "
                    f"border: 1px solid {pal.pass_border}; border-radius: 4px; padding: 2px 6px; "
                    "font-size: 10px; font-weight: 700;"
                )
            else:
                self._key_status_lbl.setText(f"KEY: {src_lbl}")
                self._key_status_lbl.setToolTip(f"API key resolved outside repo ({status.source})")
                self._key_status_lbl.setStyleSheet(
                    f"background-color: {pal.accent_blue_soft_bg}; color: {pal.accent_blue_soft_fg}; "
                    f"border: 1px solid {pal.accent_blue}; border-radius: 4px; padding: 2px 6px; "
                    "font-size: 10px; font-weight: 700;"
                )
        elif status.source == "insecure_http_blocked":
            self._key_status_lbl.setText("HTTPS REQ")
            self._key_status_lbl.setToolTip("Non-localhost http:// blocked by GATE-08-09; falling back to Offline")
            self._key_status_lbl.setStyleSheet(
                f"background-color: {pal.fail_bg}; color: {pal.fail_fg}; border: 1px solid {pal.fail_border}; "
                "border-radius: 4px; padding: 2px 6px; font-size: 10px; font-weight: 700;"
            )
        else:
            self._key_status_lbl.setText("NO KEY")
            self._key_status_lbl.setToolTip("No API key found in OS env / Windows keyring; auto-fallback to Offline Deterministic")
            self._key_status_lbl.setStyleSheet(
                f"background-color: {pal.warn_bg}; color: {pal.warn_fg}; border: 1px solid {pal.warn_border}; "
                "border-radius: 4px; padding: 2px 6px; font-size: 10px; font-weight: 700;"
            )

    def set_busy(self, busy: bool) -> None:
        self._busy = bool(busy)
        self._ask_btn.setEnabled(not self._busy)
        self._diag_btn.setEnabled(not self._busy)
        self._ask_btn.setText("Running RAG..." if self._busy else "Ask RAG Advisor")

    def display_advisory_response(self, resp: AdvisorResponse) -> None:
        self._last_response = resp
        self.set_busy(False)
        telemetry_txt = (
            f"Mode: {resp.provider_used} | RAG SHA-256: {resp.rag_sha256_verified_pct:.1f}% | "
            f"Grounding: {resp.citation_grounding_rate_pct:.1f}% | Vetoes: {len(resp.veto_reasons)} | "
            f"Trace: {len(resp.tool_trace)}"
        )
        self._telemetry_lbl.setText(telemetry_txt)
        self._telemetry_lbl.setToolTip(telemetry_txt)

        blocks: List[str] = [resp.summary_text]
        if resp.veto_reasons and "[DETERMINISTIC GUARDRAIL VETOES]" not in resp.summary_text:
            blocks.append("\n--- Deterministic Reviewer Vetoes (GATE-08-07/08) ---")
            for v in resp.veto_reasons:
                blocks.append(f"  [VETO] {v}")
        if resp.rag_chunks:
            blocks.append("\n--- Verified Local Citations (fulltext.sqlite SHA-256) ---")
            for ch in resp.rag_chunks[:6]:
                blocks.append(f"  {ch.citation_label()} [{ch.verification_level}] {ch.title}")
        elif resp.citations:
            blocks.append("\n--- Verified Local Citations ---")
            for ci in resp.citations:
                blocks.append(f"  {ci.label()} (SHA-256 verified={ci.sha256_verified})")
        self._response_view.setPlainText("\n".join(blocks))

        self._populate_tool_trace(resp.tool_trace)

        if resp.proposed_diff_cards:
            for c in resp.proposed_diff_cards:
                self._cards_by_id[c.card_id] = c
            self._populate_candidate_switcher(resp.proposed_diff_cards)
            self.display_diff_card(resp.proposed_diff_cards[0])
        else:
            self._candidate_card_ids = ()
            self._cand_row_widget.setVisible(False)

    def _populate_tool_trace(self, steps: Sequence[ToolTraceStep]) -> None:
        pal = get_palette(self._theme_name)
        self._output_tabs.setTabText(1, f"Tool Trace ({len(steps)})")
        self._trace_table.setRowCount(len(steps))
        for row, st in enumerate(steps):
            idx_it = QtWidgets.QTableWidgetItem(str(st.step_index))
            tool_it = QtWidgets.QTableWidgetItem(str(st.tool_name))
            args_it = QtWidgets.QTableWidgetItem(str(st.args_summary))
            res_it = QtWidgets.QTableWidgetItem(str(st.result_summary))
            ms_it = QtWidgets.QTableWidgetItem(f"{st.elapsed_ms:.1f}")
            args_it.setToolTip(str(st.args_summary))
            res_it.setToolTip(str(st.result_summary))
            col = QtGui.QColor(pal.pass_fg if st.ok else pal.fail_fg)
            tool_it.setForeground(QtGui.QBrush(col))
            self._trace_table.setItem(row, 0, idx_it)
            self._trace_table.setItem(row, 1, tool_it)
            self._trace_table.setItem(row, 2, args_it)
            self._trace_table.setItem(row, 3, res_it)
            self._trace_table.setItem(row, 4, ms_it)

    def _populate_candidate_switcher(self, cards: Sequence[HITLDiffCard]) -> None:
        self._candidate_card_ids = tuple(c.card_id for c in cards)
        with QtCore.QSignalBlocker(self._cand_combo):
            self._cand_combo.clear()
            for idx, card in enumerate(cards, start=1):
                pv = card.what_if_preview or {}
                tag = "★ " if idx == 1 else ""
                delta_hb = ""
                if pv.get("evaluated"):
                    gain = int(pv.get("net_hard_block_gain", 0))
                    fixed = "PASS" if pv.get("target_gate_fixed") else str(pv.get("target_gate_after") or "")
                    delta_hb = f" [HB {-gain:+d}" + (f", {fixed}]" if fixed else "]")
                self._cand_combo.addItem(f"{tag}#{idx} {card.action_id}{delta_hb}", card.card_id)
            self._cand_combo.setCurrentIndex(0)
        self._cand_row_widget.setVisible(len(cards) > 1)

    @QtCore.Slot(int)
    def _on_candidate_selected(self, idx: int) -> None:
        if idx < 0:
            return
        cid = self._cand_combo.itemData(idx)
        if cid and cid in self._cards_by_id:
            self.display_diff_card(self._cards_by_id[str(cid)])

    def display_diff_card(self, card: HITLDiffCard) -> None:
        self._cards_by_id[card.card_id] = card
        self._active_card_id = card.card_id
        if card.card_id in self._candidate_card_ids:
            with QtCore.QSignalBlocker(self._cand_combo):
                idx = self._cand_combo.findData(card.card_id)
                if idx >= 0:
                    self._cand_combo.setCurrentIndex(idx)
        else:
            self._candidate_card_ids = ()
            self._cand_row_widget.setVisible(False)

        cits = ", ".join(ci.label() for ci in card.citations[:3])
        if len(card.citations) > 3:
            cits += f" (+{len(card.citations) - 3})"
        short_sum = card.action_summary.strip().replace("\n", " ")
        if len(short_sum) > 96:
            short_sum = short_sum[:93] + "..."
        self._card_header_lbl.setText(
            f"{card.card_id} | {card.action_id} [{card.status}] — {cits}\n{short_sum}"
        )
        self._card_header_lbl.setToolTip(
            f"{card.card_id} | {card.action_id} [{card.status}]\nCitations: "
            + ", ".join(ci.label() for ci in card.citations)
            + f"\n{card.action_summary}"
        )
        pal = get_palette(self._theme_name)
        is_pending = card.status == "PENDING_HITL"
        col = pal.warn_fg if is_pending else (pal.pass_fg if card.status == "APPROVED" else pal.fail_fg)
        self._card_header_lbl.setStyleSheet(f"font-size: 11px; color: {col}; font-weight: 600;")

        # Render live deterministic FastMDAPipeline What-If Physics Preview badge
        pv = card.what_if_preview
        if isinstance(pv, Mapping) and pv.get("summary_line"):
            evaluated = bool(pv.get("evaluated"))
            fixed = bool(pv.get("target_gate_fixed"))
            net_gain = int(pv.get("net_hard_block_gain", 0))
            new_fails = pv.get("newly_failed_gates") or []
            if evaluated and (fixed or net_gain > 0) and not new_fails:
                bg, fg, bd = pal.pass_bg, pal.pass_fg, pal.pass_border
            elif evaluated and (fixed or net_gain >= 0):
                bg, fg, bd = pal.warn_bg, pal.warn_fg, pal.warn_border
            else:
                bg, fg, bd = pal.fail_bg, pal.fail_fg, pal.fail_border
            self._what_if_lbl.setText(f"What-If Solver: {pv['summary_line']}")
            self._what_if_lbl.setStyleSheet(
                f"background-color: {bg}; color: {fg}; border: 1px solid {bd}; "
                "border-radius: 4px; padding: 3px 6px; font-size: 10px; font-weight: 700;"
            )
            self._what_if_lbl.setVisible(True)
        else:
            self._what_if_lbl.setText("")
            self._what_if_lbl.setVisible(False)

        self._diff_table.setRowCount(len(card.changes))
        for row, d in enumerate(card.changes):
            self._diff_table.setItem(row, 0, QtWidgets.QTableWidgetItem(str(d.name)))
            self._diff_table.setItem(row, 1, QtWidgets.QTableWidgetItem(str(d.old_value)))
            new_item = QtWidgets.QTableWidgetItem(str(d.new_value))
            new_item.setForeground(QtGui.QBrush(QtGui.QColor(pal.accent_blue_soft_fg if pal.is_light else "#38bdf8")))
            self._diff_table.setItem(row, 2, new_item)
            self._diff_table.setItem(row, 3, QtWidgets.QTableWidgetItem(str(d.unit)))
        self._diff_table.resizeColumnsToContents()

        self._approve_btn.setEnabled(is_pending)
        self._reject_btn.setEnabled(is_pending)

    def _on_ask_clicked(self) -> None:
        q = self._query_edit.text().strip()
        if not q:
            q = "compressor diffuser tip clearance and turbine hot section safety gates"
            self._query_edit.setText(q)
        sub = str(self._subsystem_combo.currentData() or "")
        self.query_requested.emit(q, self._provider_combo.currentText(), sub)

    def _on_diagnose_clicked(self) -> None:
        q = "deterministic gate bottleneck surge margin turbine metal temperature LPBF"
        self._query_edit.setText(q)
        sub = str(self._subsystem_combo.currentData() or "")
        self.query_requested.emit(q, self._provider_combo.currentText(), sub)

    def _on_propose_clicked(self) -> None:
        aid = str(self._action_combo.currentData() or "")
        if aid:
            self.propose_action_requested.emit(aid)

    def _on_approve_clicked(self) -> None:
        if self._active_card_id:
            self.hitl_approve_requested.emit(
                self._active_card_id,
                self._engineer_id_edit.text().strip(),
                self._note_edit.text().strip(),
            )

    def _on_reject_clicked(self) -> None:
        if self._active_card_id:
            self.hitl_reject_requested.emit(
                self._active_card_id,
                self._engineer_id_edit.text().strip(),
                self._note_edit.text().strip(),
            )


class LLMAdvisorDockWidget(QtWidgets.QDockWidget):
    """Dockable PySide6 panel hosting `LLMAdvisorWidget` inside `TurbojetMainWindow`."""

    def __init__(
        self,
        *,
        catalog: Sequence[DiscreteActionSpec] = (),
        parent: Optional[QtWidgets.QWidget] = None,
    ) -> None:
        super().__init__("Cloud LLM Advisor (Local RAG + HITL)", parent)
        self.setObjectName("LLMAdvisorDock")
        self.setAllowedAreas(
            QtCore.Qt.DockWidgetArea.RightDockWidgetArea
            | QtCore.Qt.DockWidgetArea.LeftDockWidgetArea
            | QtCore.Qt.DockWidgetArea.BottomDockWidgetArea
        )
        self.setFeatures(
            QtWidgets.QDockWidget.DockWidgetFeature.DockWidgetMovable
            | QtWidgets.QDockWidget.DockWidgetFeature.DockWidgetFloatable
            | QtWidgets.QDockWidget.DockWidgetFeature.DockWidgetClosable
        )
        self._panel = LLMAdvisorWidget(catalog=catalog, parent=self)
        self._scroll = QtWidgets.QScrollArea(self)
        self._scroll.setWidgetResizable(True)
        self._scroll.setFrameShape(QtWidgets.QFrame.Shape.NoFrame)
        self._scroll.setHorizontalScrollBarPolicy(QtCore.Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        self._scroll.setVerticalScrollBarPolicy(QtCore.Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        self._scroll.setWidget(self._panel)
        self.setWidget(self._scroll)
        self.setMinimumWidth(250)

    @property
    def panel(self) -> LLMAdvisorWidget:
        return self._panel

    def apply_theme(self, theme_name: str) -> None:
        self._panel.apply_theme(theme_name)
