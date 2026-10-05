"""Contracts that are specified but NOT yet implemented.

Each entry is a feature another agent wrote a test for before building
it. They are marked xfail(strict=True) by conftest so that:

  * a red suite means a REGRESSION, not a backlog -- which is the only
    way 2,500 green tests mean anything on a real-money system;
  * strict=True makes the marker a tripwire in BOTH directions. A
    quarantined test that starts PASSING fails the build until its
    node id is deleted from here, so landing a feature cannot leave a
    stale xfail claiming the work is still outstanding.

Deliberately NOT listed, because these are real defects rather than
unfinished features and must stay red until fixed:

  * tests/test_fee_tier_wiring.py::TestFxIsNeutral::test_execution_still_reexports_them
  * tests/test_learning_advisor.py::TestFeedPathIsWired::test_engine_evaluation_writes_an_advisory_row
  * tests/test_learning_advisor.py::TestFeedPathIsWired::test_symbol_only_argument_is_still_threaded
  * tests/test_maker_aware_fee_wall.py::TestMakerFloorArithmetic::test_maker_entry_floor_is_the_requested_value
  * tests/test_maker_floor_ab.py::TestShareColumns::test_columns_bracket_the_schedule
  * tests/test_model_trainer.py::test_leakage_unknown_without_holding_periods

See docs/TEST_TRIAGE_2026_10_05.md for the full classification.
To build one: implement the feature, delete its node ids below, and the
strict marker stops firing the moment the test goes green.
"""

UNIMPLEMENTED_CONTRACTS = {
    "collection_admission": (
        "no collection mode exists. The engines reject a 'backtest=' kwarg, tools/demo_autopilot has no ORDER_PLACING_MODES/ARMED_MODES and rejects 'demo-collect', and the labelability gate is missing from the decision engine while strategy_engine still rejects on barrier geometry that is always None there.",
        (
            "tests/test_collection_admission.py::TestDemoCollectMode::test_demo_collect_places_orders",
            "tests/test_collection_admission.py::TestDemoCollectMode::test_demo_collect_requires_acknowledgement",
            "tests/test_collection_admission.py::TestDemoCollectMode::test_mode_exists",
            "tests/test_collection_admission.py::TestDemoCollectMode::test_recording_modes_do_not_place_orders",
            "tests/test_collection_admission.py::TestExecutionReady::test_collect_arms_execution_under_collection",
            "tests/test_collection_admission.py::TestExecutionReady::test_collect_does_not_arm_execution_in_backtest",
            "tests/test_collection_admission.py::TestExecutionReady::test_collect_does_not_arm_execution_normally",
            "tests/test_collection_admission.py::TestFillsAreStamped::test_demo_recorder_stamps_collection_fills",
            "tests/test_collection_admission.py::TestLabelabilityIsNotAVeto::test_gate_lives_where_barriers_are_computed",
            "tests/test_collection_admission.py::TestLabelabilityIsNotAVeto::test_strategy_engine_no_longer_gates_on_absent_geometry",
            "tests/test_collection_admission.py::TestRiskRewardGate::test_low_rr_allowed_under_collection",
            "tests/test_collection_admission.py::TestRiskRewardGate::test_rr_waiver_excludes_backtests",
            "tests/test_collection_admission.py::TestVerdictTier::test_backtest_excluded",
            "tests/test_collection_admission.py::TestVerdictTier::test_collect_under_collection",
        ),
    ),
    "funding_journal": (
        "funding is priced per position but never written to the close record: 'funding_paid' and 'funding_interval_hours' are absent from every journal write, and storage/size_math.compute_correction takes no 'opened_at', so funding cannot be attributed to the holding window it accrued in.",
        (
            "tests/test_funding_wiring.py::TestEngineActuallySubtractsFunding::test_every_trade_record_carries_the_audit_fields",
            "tests/test_funding_wiring.py::TestEngineActuallySubtractsFunding::test_hold_inside_one_interval_pays_a_MEASURED_zero",
            "tests/test_funding_wiring.py::TestEngineActuallySubtractsFunding::test_long_pnl_is_reduced_by_the_funding_it_paid",
            "tests/test_funding_wiring.py::TestEngineActuallySubtractsFunding::test_negative_rate_reverses_which_side_pays",
            "tests/test_funding_wiring.py::TestEngineActuallySubtractsFunding::test_rate_without_interval_is_still_unmeasured",
            "tests/test_funding_wiring.py::TestEngineActuallySubtractsFunding::test_short_pnl_is_INCREASED_by_the_funding_it_received",
            "tests/test_funding_wiring.py::TestEngineActuallySubtractsFunding::test_unmeasured_funding_is_not_subtracted_and_is_labelled",
            "tests/test_funding_wiring.py::TestFundingSurvivesIntoTheExport::test_export_marks_an_unpriced_run_rather_than_looking_clean",
            "tests/test_funding_wiring.py::TestFundingSurvivesIntoTheExport::test_exported_pnl_is_already_net_of_funding",
            "tests/test_funding_wiring.py::TestFundingSurvivesIntoTheExport::test_written_export_carries_funding_on_every_trade",
            "tests/test_funding_wiring.py::TestJournalPathReportsFundingAdditively::test_demo_record_carries_the_funding_fields",
            "tests/test_funding_wiring.py::TestJournalPathReportsFundingAdditively::test_engine_unrecognised_side_is_unpriceable_not_free",
            "tests/test_funding_wiring.py::TestJournalPathReportsFundingAdditively::test_epoch_and_iso_agree",
            "tests/test_funding_wiring.py::TestJournalPathReportsFundingAdditively::test_journal_hold_is_priced_from_the_localised_span",
            "tests/test_funding_wiring.py::TestJournalPathReportsFundingAdditively::test_journal_pnl_is_untouched_by_funding",
            "tests/test_funding_wiring.py::TestJournalPathReportsFundingAdditively::test_missing_hold_span_is_unpriceable_not_free",
            "tests/test_funding_wiring.py::TestJournalPathReportsFundingAdditively::test_short_journal_row_earns_the_funding",
            "tests/test_funding_wiring.py::TestJournalPathReportsFundingAdditively::test_sub_interval_hold_is_a_measured_zero",
            "tests/test_funding_wiring.py::TestJournalPathReportsFundingAdditively::test_unparseable_timestamp_is_unpriceable",
            "tests/test_funding_wiring.py::TestJournalPathReportsFundingAdditively::test_unrecognised_side_is_unpriceable_not_free",
        ),
    ),
    "paper_provenance": (
        "PAPER_PROVENANCE does not exist in app.services.execution_safety_service, so paper-engine fills cannot be stamped as distinct from venue fills.",
        (
            "tests/test_fee_tier_wiring.py::TestOneWriterThreePaths::test_paper_path_stamps_its_provenance",
        ),
    ),
    "maker_recost_single_source": (
        "tools/maker_recost.py duplicates FEE_TO_RISK_MAX as a local literal and hardcodes the maker/taker floors instead of importing decision.risk.fee_wall.min_stop_fraction, so the measurement can silently drift from the wall it measures.",
        (
            "tests/test_fee_wall_maker_floor.py::TestMakerRecostDelegates::test_recost_floor_is_not_the_naive_formula",
            "tests/test_fee_wall_maker_floor.py::TestMakerRecostDelegates::test_recost_floors_match_the_gate",
            "tests/test_fee_wall_maker_floor.py::TestMakerRecostDelegates::test_recost_imports_the_gate_not_a_copy",
        ),
    ),
    "fvg_min_stop": (
        "AEGIS_FVG_MIN_STOP is defined nowhere in the product; strategy/fvg.py::_structural_levels forms geometry with no width cutoff, so a 0.02 percent stop is offered under a configured 0.30 percent floor.",
        (
            "tests/test_fvg_min_stop_filter.py::TestFilterRefusesNarrowGeometry::test_narrow_stop_is_refused",
            "tests/test_fvg_min_stop_filter.py::TestFilterRefusesNarrowGeometry::test_short_side_is_filtered_too",
            "tests/test_fvg_min_stop_filter.py::TestFilterRefusesNarrowGeometry::test_the_comparison_is_against_real_width",
        ),
    ),
    "phase16_fx_rate": (
        "build_phase_report never populates 'fx_rate'/'fx_env', though analytics_panel.py already renders the row for them and execution.realised_fees.inr_per_usd() works. The consumer is built; the producer is not.",
        (
            "tests/test_realised_fee_fx_gate.py::TestPhase16PanelNamesTheMissingVariable::test_set_fx_shows_the_rate_and_drops_the_warning",
            "tests/test_realised_fee_fx_gate.py::TestPhase16PanelNamesTheMissingVariable::test_unset_fx_says_cannot_measure_tier",
        ),
    ),
}

# Flattened for the collection hook in tests/conftest.py.
CONTRACT_OF = {
    "tests/test_collection_admission.py::TestLabelabilityIsNotAVeto::test_strategy_engine_no_longer_gates_on_absent_geometry": "collection_admission",
    "tests/test_collection_admission.py::TestLabelabilityIsNotAVeto::test_gate_lives_where_barriers_are_computed": "collection_admission",
    "tests/test_collection_admission.py::TestRiskRewardGate::test_low_rr_allowed_under_collection": "collection_admission",
    "tests/test_collection_admission.py::TestRiskRewardGate::test_rr_waiver_excludes_backtests": "collection_admission",
    "tests/test_collection_admission.py::TestVerdictTier::test_collect_under_collection": "collection_admission",
    "tests/test_collection_admission.py::TestVerdictTier::test_backtest_excluded": "collection_admission",
    "tests/test_collection_admission.py::TestExecutionReady::test_collect_arms_execution_under_collection": "collection_admission",
    "tests/test_collection_admission.py::TestExecutionReady::test_collect_does_not_arm_execution_normally": "collection_admission",
    "tests/test_collection_admission.py::TestExecutionReady::test_collect_does_not_arm_execution_in_backtest": "collection_admission",
    "tests/test_collection_admission.py::TestDemoCollectMode::test_mode_exists": "collection_admission",
    "tests/test_collection_admission.py::TestDemoCollectMode::test_demo_collect_places_orders": "collection_admission",
    "tests/test_collection_admission.py::TestDemoCollectMode::test_demo_collect_requires_acknowledgement": "collection_admission",
    "tests/test_collection_admission.py::TestDemoCollectMode::test_recording_modes_do_not_place_orders": "collection_admission",
    "tests/test_collection_admission.py::TestFillsAreStamped::test_demo_recorder_stamps_collection_fills": "collection_admission",
    "tests/test_funding_wiring.py::TestEngineActuallySubtractsFunding::test_long_pnl_is_reduced_by_the_funding_it_paid": "funding_journal",
    "tests/test_funding_wiring.py::TestEngineActuallySubtractsFunding::test_short_pnl_is_INCREASED_by_the_funding_it_received": "funding_journal",
    "tests/test_funding_wiring.py::TestEngineActuallySubtractsFunding::test_negative_rate_reverses_which_side_pays": "funding_journal",
    "tests/test_funding_wiring.py::TestEngineActuallySubtractsFunding::test_hold_inside_one_interval_pays_a_MEASURED_zero": "funding_journal",
    "tests/test_funding_wiring.py::TestEngineActuallySubtractsFunding::test_unmeasured_funding_is_not_subtracted_and_is_labelled": "funding_journal",
    "tests/test_funding_wiring.py::TestEngineActuallySubtractsFunding::test_rate_without_interval_is_still_unmeasured": "funding_journal",
    "tests/test_funding_wiring.py::TestEngineActuallySubtractsFunding::test_every_trade_record_carries_the_audit_fields": "funding_journal",
    "tests/test_funding_wiring.py::TestJournalPathReportsFundingAdditively::test_journal_pnl_is_untouched_by_funding": "funding_journal",
    "tests/test_funding_wiring.py::TestJournalPathReportsFundingAdditively::test_short_journal_row_earns_the_funding": "funding_journal",
    "tests/test_funding_wiring.py::TestJournalPathReportsFundingAdditively::test_missing_hold_span_is_unpriceable_not_free": "funding_journal",
    "tests/test_funding_wiring.py::TestJournalPathReportsFundingAdditively::test_unparseable_timestamp_is_unpriceable": "funding_journal",
    "tests/test_funding_wiring.py::TestJournalPathReportsFundingAdditively::test_journal_hold_is_priced_from_the_localised_span": "funding_journal",
    "tests/test_funding_wiring.py::TestJournalPathReportsFundingAdditively::test_sub_interval_hold_is_a_measured_zero": "funding_journal",
    "tests/test_funding_wiring.py::TestJournalPathReportsFundingAdditively::test_epoch_and_iso_agree": "funding_journal",
    "tests/test_funding_wiring.py::TestJournalPathReportsFundingAdditively::test_demo_record_carries_the_funding_fields": "funding_journal",
    "tests/test_funding_wiring.py::TestJournalPathReportsFundingAdditively::test_unrecognised_side_is_unpriceable_not_free": "funding_journal",
    "tests/test_funding_wiring.py::TestJournalPathReportsFundingAdditively::test_engine_unrecognised_side_is_unpriceable_not_free": "funding_journal",
    "tests/test_funding_wiring.py::TestFundingSurvivesIntoTheExport::test_written_export_carries_funding_on_every_trade": "funding_journal",
    "tests/test_funding_wiring.py::TestFundingSurvivesIntoTheExport::test_exported_pnl_is_already_net_of_funding": "funding_journal",
    "tests/test_funding_wiring.py::TestFundingSurvivesIntoTheExport::test_export_marks_an_unpriced_run_rather_than_looking_clean": "funding_journal",
    "tests/test_fee_tier_wiring.py::TestOneWriterThreePaths::test_paper_path_stamps_its_provenance": "paper_provenance",
    "tests/test_fee_wall_maker_floor.py::TestMakerRecostDelegates::test_recost_floors_match_the_gate": "maker_recost_single_source",
    "tests/test_fee_wall_maker_floor.py::TestMakerRecostDelegates::test_recost_imports_the_gate_not_a_copy": "maker_recost_single_source",
    "tests/test_fee_wall_maker_floor.py::TestMakerRecostDelegates::test_recost_floor_is_not_the_naive_formula": "maker_recost_single_source",
    "tests/test_fvg_min_stop_filter.py::TestFilterRefusesNarrowGeometry::test_narrow_stop_is_refused": "fvg_min_stop",
    "tests/test_fvg_min_stop_filter.py::TestFilterRefusesNarrowGeometry::test_the_comparison_is_against_real_width": "fvg_min_stop",
    "tests/test_fvg_min_stop_filter.py::TestFilterRefusesNarrowGeometry::test_short_side_is_filtered_too": "fvg_min_stop",
    "tests/test_realised_fee_fx_gate.py::TestPhase16PanelNamesTheMissingVariable::test_unset_fx_says_cannot_measure_tier": "phase16_fx_rate",
    "tests/test_realised_fee_fx_gate.py::TestPhase16PanelNamesTheMissingVariable::test_set_fx_shows_the_rate_and_drops_the_warning": "phase16_fx_rate",
}
