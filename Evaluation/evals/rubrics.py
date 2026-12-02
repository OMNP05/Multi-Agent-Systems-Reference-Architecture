"""Editable G-Eval rubrics (J1 to J5). Change the wording here and re-run with --force; no code changes needed.

INPUT is the readable requirements text; ACTUAL OUTPUT is the readable BOM; RETRIEVAL CONTEXT (J4, J5) is the cited KB text.
"""

RUBRICS = {
    'J1': {
        'name': 'Requirement Coverage Quality',
        'params': ['INPUT', 'ACTUAL_OUTPUT'],
        'steps': [
            'List every functional (FR) and non-functional (NFR) requirement in the INPUT.',
            'For each one, find the components in the ACTUAL OUTPUT whose Satisfies list names the matching requirement (the output renumbers them R1, R2, ... and gives a map of id to text).',
            'Check that the linked component genuinely addresses what the requirement asks for, not merely that a link exists.',
            'Penalise components linked to requirements they do not serve, and requirements served only by an unrelated component.',
            'Requirements marked deferred, unaddressed or ambiguous are acceptable if the output handles them sensibly (a question asked, a reason given); penalise silent omissions.',
            'Score high only when almost every requirement has a fitting component and links are accurate.',
        ],
    },
    'J2': {
        'name': 'NFR Alignment',
        'params': ['INPUT', 'ACTUAL_OUTPUT'],
        'steps': [
            'Extract the non-functional targets in the INPUT: availability, recovery (RPO and RTO), security, compliance, data residency, latency, scalability, retention, cost.',
            'For each target, check that the ACTUAL OUTPUT contains at least one component whose purpose or justification addresses it with a sound rationale.',
            'Check that numeric targets (percentages, times, counts) mentioned in the output match the INPUT and are not invented or altered.',
            'Penalise NFRs with no corresponding component, unless the output explicitly flags them as needing clarification.',
            'Score high only when the BOM visibly supports the stated non-functional targets.',
        ],
    },
    'J3': {
        'name': 'Scale Appropriateness',
        'params': ['INPUT', 'ACTUAL_OUTPUT'],
        'steps': [
            'Read the scale tier, employee count and end-user count in the INPUT.',
            'Small tiers (T1, T2) should get a lean BOM: no multi-region, disaster-recovery or heavy scaling components unless a requirement demands them.',
            'Large tiers (T5 to T7) are expected to show high availability, disaster recovery, scaling and observability components.',
            'Mid tiers (T3, T4) should sit between these.',
            'Penalise over-engineering for small scale and under-engineering for large scale equally.',
            'Score high only when the size and sophistication of the component set fit the organisation.',
        ],
    },
    'J4': {
        'name': 'Justification Quality',
        'params': ['INPUT', 'ACTUAL_OUTPUT', 'RETRIEVAL_CONTEXT'],
        'steps': [
            'For each component in the ACTUAL OUTPUT, read its purpose and justification.',
            'A good justification names the actual requirement need from the INPUT; penalise generic text that could apply to any project.',
            'Penalise justifications that merely repeat the purpose.',
            'Check consistency with the cited knowledge-base text in the RETRIEVAL CONTEXT: the justification must not contradict it.',
            'Score high only when most justifications are specific, logical and consistent with the evidence.',
        ],
    },
    'J5': {
        'name': 'Component Selection Quality',
        'params': ['INPUT', 'ACTUAL_OUTPUT', 'RETRIEVAL_CONTEXT'],
        'steps': [
            'From the INPUT, decide which supporting capabilities the solution clearly needs: identity and access, secrets, monitoring and alerting, backup and recovery, data protection, model access and so on.',
            'Check the selected components cover those needs; penalise any clearly needed component that is missing without a reason.',
            'Penalise components that no requirement justifies (needless additions).',
            'Check that each rejected component has a valid reason that is consistent with the INPUT.',
            'Use the RETRIEVAL CONTEXT to confirm that selected components are real knowledge-base components.',
            'Score high only when the set is complete, lean and well explained.',
        ],
    },
}
