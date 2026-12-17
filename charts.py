"""Fuller invented charts for the three example patients, read only by the
autopilot's chart agent. The screener never sees these: it sees the short
summary on the page plus the answers the chart agent gives, one question at a time.

All invented. Not real people. Facts are consistent with each example summary,
and some are deliberately unfavourable (so answers can rule trials out, too).
"""
from __future__ import annotations

CHARTS: dict[int, str] = {
    1: """INVENTED DEMO CHART - not a real person.
Patient: 62-year-old woman. Non-small cell lung cancer, adenocarcinoma, stage IV (bone and contralateral lung metastases), diagnosed March 2025 by bronchoscopic biopsy.
Biomarkers: EGFR negative, ALK negative, ROS1 negative, KRAS G12C positive, PD-L1 TPS 60%.
Treatment history: carboplatin + pemetrexed + pembrolizumab x 4 cycles (April-June 2025), then pemetrexed + pembrolizumab maintenance. Last dose of pemetrexed + pembrolizumab on 20 October 2026. Radiographic progression on CT in October 2026. No prior KRAS G12C inhibitor. No other investigational agents ever. Not currently enrolled in any other clinical study.
Radiotherapy: palliative radiotherapy 20 Gy in 5 fractions to the left femur, completed April 2025. No radiotherapy to the chest.
Surgery: no surgery for lung cancer. No major surgery in the past 12 months.
Immune-related adverse events: grade 2 hypothyroidism from pembrolizumab (September 2025), controlled on levothyroxine. No pneumonitis, no colitis, no hepatitis, no other immune-related events.
Residual toxicity: grade 1 peripheral neuropathy; all other toxicities from prior therapy resolved to grade 0-1.
Autoimmune disease: none other than the treatment-related hypothyroidism above. No systemic corticosteroids or other immunosuppressive drugs in the past 2 years.
Brain and CNS: brain MRI November 2026 shows no brain metastases, no leptomeningeal disease. No spinal cord compression. No history of seizures.
Lungs: no interstitial lung disease, no history of pneumonitis.
Heart: no myocardial infarction, heart failure, or arrhythmia. Echocardiogram 2025: LVEF 60%. ECG December 2026: QTc 428 ms.
Infections: no active infection. HIV test negative (2025). Hepatitis B surface antigen negative, hepatitis C antibody negative (2025). No tuberculosis history.
Other cancers: basal cell carcinoma of the skin, excised in 2019, no recurrence. No other malignancy.
Other conditions: controlled hypertension on amlodipine. No diabetes. No organ transplant.
Performance status: ECOG 1. Karnofsky performance status 80%.
Labs December 2026: ANC 2.4 x10^9/L, hemoglobin 11.3 g/dL, platelets 215 x10^9/L, creatinine 0.9 mg/dL, creatinine clearance about 72 mL/min, total bilirubin 0.6 mg/dL, AST 28 U/L, ALT 31 U/L, albumin 3.8 g/dL, INR 1.0. Lab reference upper limits of normal: total bilirubin 1.2 mg/dL, AST 40 U/L, ALT 40 U/L, creatinine 1.1 mg/dL. So bilirubin is 0.5 x ULN, AST 0.7 x ULN, ALT 0.8 x ULN.
Reproductive: postmenopausal since 2012. Not pregnant, not breastfeeding.
Function: able to swallow tablets; no malabsorption. Weight 64 kg, height 165 cm; can lie flat and still for scans.
Allergies: penicillin (rash). No known allergy to monoclonal antibodies.
Prognosis: life expectancy estimated by her oncologist as more than 6 months.
Palliative care: no palliative care consultation so far.
Consent: she has been told about clinical trial options, is willing and able to give written informed consent, and will comply with study visits.""",

    2: """INVENTED DEMO CHART - not a real person.
Patient: 54-year-old man. Non-small cell lung cancer, adenocarcinoma, stage IIIA (T2b N2 M0), diagnosed November 2026. Mediastinoscopy confirmed single-station N2 disease (station 4R). PET-CT November 2026: no distant metastases.
Biomarkers: EGFR exon 19 deletion positive, ALK negative, ROS1 negative, PD-L1 TPS 5%.
Treatment history: none. Treatment-naive: no chemotherapy, immunotherapy, targeted therapy, radiotherapy or surgery for lung cancer. Not enrolled in any other clinical study.
Surgery: the thoracic surgery team considers the tumour resectable and the patient medically fit for lobectomy.
Lung function: FEV1 2.9 L (85% predicted), DLCO 80% predicted.
Brain and CNS: brain MRI December 2026 shows no brain metastases, no leptomeningeal disease. No seizures.
Heart: no cardiac history. LVEF 62%. QTc 410 ms.
Infections: no active infection. HIV negative, hepatitis B surface antigen negative, hepatitis C antibody negative (December 2026).
Other cancers: none.
Autoimmune disease: none. No corticosteroids or immunosuppressants. No interstitial lung disease.
Other conditions: none. Never smoker.
Performance status: ECOG 0. Karnofsky performance status 100%.
Labs December 2026: ANC 3.1 x10^9/L, hemoglobin 13.8 g/dL, platelets 260 x10^9/L, creatinine 1.0 mg/dL, creatinine clearance about 95 mL/min, total bilirubin 0.5 mg/dL, AST 22 U/L, ALT 25 U/L. Lab upper limits of normal: bilirubin 1.2 mg/dL, AST 40 U/L, ALT 40 U/L.
Reproductive: his partner is of childbearing potential; he agrees to use effective contraception during and after the study.
Function: able to swallow tablets.
Prognosis: life expectancy more than 12 months.
Consent: willing and able to give written informed consent and to follow the study schedule.""",

    3: """INVENTED DEMO CHART - not a real person.
Patient: 71-year-old woman. Non-small cell lung cancer, squamous cell, stage IVB (liver and adrenal metastases), diagnosed June 2025.
Biomarkers: EGFR, ALK, ROS1 and KRAS not tested (squamous histology, insufficient tissue). PD-L1 TPS below 1%.
Treatment history: carboplatin + paclitaxel + pembrolizumab x 4 cycles, then pembrolizumab maintenance; progression September 2026. Then docetaxel x 3 cycles; last docetaxel dose on 2 December 2026; progression December 2026. Two prior lines of systemic therapy. Not enrolled in any other clinical study.
Immune-related adverse events: grade 2 pneumonitis from pembrolizumab in March 2026, treated with prednisone, resolved; pembrolizumab was then resumed. No corticosteroids since May 2026.
Residual toxicity: grade 2 peripheral neuropathy from paclitaxel, ongoing.
Brain and CNS: two brain metastases treated with stereotactic radiosurgery in October 2026, stable on follow-up MRI; no steroids for them. No leptomeningeal disease. No seizures.
Heart: no heart failure. LVEF 55%. ECG December 2026: QTc 452 ms.
Infections: no active infection. HIV negative, hepatitis B surface antigen negative, hepatitis C antibody negative (2025).
Other cancers: none.
Autoimmune disease: none apart from the treatment-related pneumonitis above.
Other conditions: type 2 diabetes on metformin, HbA1c 7.4%. Former smoker, 45 pack-years. Weight loss of 6% over the past 3 months.
Performance status: ECOG 2. Karnofsky performance status 60%.
Labs December 2026: ANC 1.6 x10^9/L, hemoglobin 9.8 g/dL, platelets 140 x10^9/L, creatinine 1.3 mg/dL, creatinine clearance about 45 mL/min, total bilirubin 0.9 mg/dL, AST 41 U/L, ALT 38 U/L, albumin 3.1 g/dL. Lab upper limits of normal: bilirubin 1.2 mg/dL, AST 40 U/L, ALT 40 U/L. So AST is 1.0 x ULN.
Reproductive: postmenopausal. Not breastfeeding.
Function: able to swallow tablets.
Prognosis: life expectancy estimated by her oncologist at 3 to 6 months.
Palliative care: palliative care consultation in October 2026; followed by the palliative care team.
Consent: willing and able to give written informed consent.""",
}


def chart_for(example: int | None) -> str | None:
    try:
        return CHARTS.get(int(example)) if example is not None else None
    except (TypeError, ValueError):
        return None
