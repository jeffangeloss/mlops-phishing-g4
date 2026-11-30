# Concordancia del extractor con el CSV de PhiUSIIL

Generado por `src/concordancia.py` el 2026-11-21 14:59 UTC sobre 235795 filas (huella SHA-256 `a236549cd369cd80…`). Cada porcentaje indica en cuántas filas la característica que calcula `src/extractor.py` desde la URL coincide con la del CSV, con tolerancia de 0.001 en las características reales.

11 de las 20 características coinciden en al menos el 99,5 % de las filas. Las demás difieren por las razones de la columna Nota, y el modelo se entrena con los valores del extractor, de modo que el entrenamiento y el servicio calculan cada característica con el mismo código.

| Característica | Total (%) | Phishing (%) | Legítimas (%) | Correlación | Nota |
|---|---|---|---|---|---|
| URLLength | 20.63 | 48.19 | 0.0 | 1.0 | En el CSV, las URL legítimas tienen un carácter menos que su longitud real y parte de las de phishing no; el extractor usa la longitud real |
| DomainLength | 100.0 | 100.0 | 100.0 | 1.0 |  |
| IsDomainIP | 99.98 | 99.96 | 100.0 | 0.9689 |  |
| CharContinuationRate | 100.0 | 100.0 | 100.0 | 0.9998 |  |
| TLDLegitimateProb | 100.0 | 100.0 | 100.0 | 1.0 |  |
| URLCharProb | 1.34 | 2.5 | 0.47 | 0.9616 | La tabla original de probabilidades de caracteres no está publicada; el extractor aprende una con las URL de entrenamiento |
| TLDLength | 100.0 | 100.0 | 100.0 | 1.0 |  |
| NoOfSubDomain | 100.0 | 100.0 | 100.0 | 1.0 |  |
| HasObfuscation | 99.83 | 99.6 | 100.0 | 0.7388 |  |
| NoOfObfuscatedChar | 99.77 | 99.47 | 100.0 | 0.7865 |  |
| ObfuscationRatio | 99.75 | 99.41 | 100.0 | 0.6836 | Hereda la diferencia de URLLength |
| NoOfLettersInURL | 26.73 | 62.43 | 0.0 | 0.9998 | El CSV cuenta sobre la URL sin el último carácter en la mayoría de las filas; el extractor cuenta sobre la URL completa sin esquema ni www |
| LetterRatioInURL | 20.46 | 47.79 | 0.0 | 0.9967 | Hereda las diferencias de NoOfLettersInURL y de URLLength |
| NoOfDegitsInURL | 99.49 | 98.8 | 100.0 | 1.0 |  |
| DegitRatioInURL | 92.02 | 84.56 | 97.61 | 0.9996 | Hereda la diferencia de URLLength |
| NoOfEqualsInURL | 99.89 | 99.75 | 100.0 | 0.9994 |  |
| NoOfQMarkInURL | 99.99 | 99.99 | 100.0 | 0.9993 |  |
| NoOfAmpersandInURL | 98.65 | 96.86 | 100.0 | 0.2388 |  |
| NoOfOtherSpecialCharsInURL | 92.94 | 83.51 | 100.0 | 0.9781 | Igual que las letras, el CSV omite el último carácter en parte de las filas |
| SpacialCharRatioInURL | 36.54 | 49.09 | 27.15 | 0.9637 | Hereda las diferencias de los especiales y de URLLength |
