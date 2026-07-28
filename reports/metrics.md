# Error clustering & routing report

- records: 144 (BGL alerts + own errors)
- HDBSCAN: 7 clusters, noise_fraction 0.13, **DBCV 0.791**
  (DBCV, not silhouette — silhouette assumes convex clusters and misleads on density-based ones)
- Router: XGBoost on engineered features, 5-fold StratifiedKFold

## Classification report (CV predictions)
```
              precision    recall  f1-score   support

           0       1.00      1.00      1.00        30
           1       1.00      0.86      0.92         7
           2       0.00      0.00      0.00        10
           3       0.83      1.00      0.91        50
           4       1.00      0.91      0.95        11
           5       0.89      1.00      0.94         8
           6       1.00      1.00      1.00         9

    accuracy                           0.90       125
   macro avg       0.82      0.82      0.82       125
weighted avg       0.85      0.90      0.87       125

```

## Cluster vs raw BGL label
```
label    APPCHILD  APPOUT  APPREAD  APPRES  APPSEV  APPTO  KERNDTLB  KERNMNTF  KERNREC  KERNRTSP  KERNSTOR  KERNTERM  sqlalchemy.exc.ProgrammingError
cluster                                                                                                                                              
-1              1       1        3       4       0      2         0         0        5         2         0         0                                1
 0              0       0        0       0       0      0         0         0        0         0        30         0                                0
 1              0       0        0       0       0      0         0         0        0         0         0         7                                0
 2              0       0        0       0       0      0        10         0        0         0         0         0                                0
 3              0       0        0       0       0      0        50         0        0         0         0         0                                0
 4              0       0        0       0       0      0         0        11        0         0         0         0                                0
 5              0       0        0       0       8      0         0         0        0         0         0         0                                0
 6              0       0        0       0       9      0         0         0        0         0         0         0                                0
```

![clusters](cluster_map.png)
![confusion](confusion_matrix.png)
![pr](pr_curves.png)
![shap](shap_beeswarm.png)
