# Contraste local · resultado del experimento

Se ejecutó una vez el conjunto final de [contraste local v1](contrast-study.md) tras congelar el código y el protocolo. El baseline de esta comparación solo se ajustó con la partición sintética de entrenamiento y se calibró con normales aparte. El modelo operativo y las cifras históricas de MVTec bottle se mantienen en el [registro de evaluación](evaluation.md).

## Resultado final

| Métrica | RGB | RGB + contraste |
| --- | ---: | ---: |
| Recall global | 3/72 (4.2 %) | 41/72 (56.9 %) |
| Falsos negativos | 69/72 | 31/72 |
| Falsos positivos | 1/24 (4.2 %) | 1/24 (4.2 %) |
| Precisión | 3/4 (75.0 %) | 41/42 (97.6 %) |
| AUROC | 0.5006 | 0.7642 |
| Average precision | 0.7501 | 0.9217 |
| Puntuación p50 / p95 | 1.62 / 2.18 ms | 2.96 / 3.80 ms |
| Pico de asignaciones trazadas | 850,433 B | 1,468,519 B |

Ambos métodos puntuaron 96/96 entradas sin errores. Al aplicar el límite retrospectivo de un falso positivo sobre 24 normales, los conteos se mantuvieron iguales en ambos modelos. Las métricas de ranking también subieron, lo que indica mejor discriminación dentro del generador. La prevalencia artificial fue 75 %, referencia importante para interpretar AP y precisión.

| Defecto | RGB | RGB + contraste | Recuperadas | Perdidas |
| --- | ---: | ---: | ---: | ---: |
| Pequeño | 1/24 | 16/24 | 15 | 0 |
| Contaminación | 1/24 | 24/24 | 23 | 0 |
| Bajo contraste | 1/24 | 1/24 | 0 | 0 |

El candidato añade una señal de gradiente por parche y una pasada de extracción tras la misma decodificación. Reutiliza NumPy y Pillow. El pico trazado mide asignaciones observadas durante puntuación con `tracemalloc`, excluyendo RSS y memoria del entrenamiento. La latencia se midió sin activar el trazador. Windows x64, Python 3.15.2. Se mantiene la compatibilidad declarada 3.12–3.15 del sprint anterior, con ejecución verificada en 3.15.2 y sin cambios de dependencias.

La variante queda como experimento. Las tres mutaciones de cada captura están correlacionadas y el generador favorece defectos con bordes definidos. El defecto de bajo contraste sigue siendo una limitación. Un siguiente estudio necesita capturas independientes por familia o sesión, con luz y alineación representativas de la estación.

## Reproducción

```powershell
.\.venv\Scripts\python.exe -m pytest tests/test_contrast_study.py tests/test_vision.py
.\.venv\Scripts\python.exe -m visionline.contrast_study artifacts/contrast-dev.json
.\.venv\Scripts\python.exe -m visionline.contrast_study artifacts/contrast-final.json --split final
```

Se aprobaron 12 pruebas focalizadas. Usa rutas de salida nuevas y reserva el test final para reproducir el protocolo congelado. DevelopAnything efectivo: 1.0.0-rc.10, SHA-256 `ec6c96b9cc635e648826710fcb2d991da6cc712d880e2fa1ed8be4f78bff4d16`. Las huellas previas al test están en el [checkpoint](../CONTINUE_NEXT_SESSION.md).
