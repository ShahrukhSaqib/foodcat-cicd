# FoodCat — Explainable Food Delivery Time Prediction

<img src="web/logo.png" alt="FoodCat logo" width="240">

[![Python 3.12](https://img.shields.io/badge/Python-3.12-3776AB)](https://www.python.org/downloads/)

**[Open the live FoodCat dashboard](http://54.252.210.15)**

## Project overview

FoodCat estimates food delivery time in minutes from 16 inputs that describe the rider, restaurant, order, timing and delivery conditions. The application generates each prediction dynamically with a fitted LightGBM pipeline. Users can request a custom LIME explanation, an exact SHAP explanation, or a comparison of both for the same prediction.

## Live application and usage instructions

1. Choose an **Example order** or select **Custom delivery** and enter its details. Use **Advanced Model Inputs** to inspect or override the profile values.
2. Select **Predict Delivery Time** to see the LightGBM estimate.
3. Select **Explain with LIME** or **Explain with SHAP** to inspect the prediction. After generating both, select **Compare LIME and SHAP** to see where the explanations agree.

The example orders pair fictional restaurants and riders with illustrative delivery conditions. Use them to explore the dashboard before entering a custom delivery.

## Key application features

- Five editable delivery scenarios and validation against the model's accepted inputs.
- Local surrogate coefficients and a fidelity score for LIME.
- A SHAP waterfall that traces the background baseline through the 16 feature contributions to the prediction.
- A comparison that reuses the two explanations for the same delivery inputs.

## Dataset and preprocessing

The study used the Zomato Delivery Operations Analytics Dataset. Removing incomplete and inconsistent rows retained **37,909 of 45,584 observations**. The target was recorded delivery time in minutes. [Dataset source](https://www.kaggle.com/datasets/saurabhbadole/zomato-delivery-operations-analytics-dataset)

| Step | Experimental setup |
| --- | --- |
| Feature engineering | Haversine distance in kilometres, order hour, weekday, and the elapsed time from order to pickup |
| Model inputs | 16 original features, comprising 9 numerical and 7 categorical features |
| Data split | 80% training and 20% held out, using seed 42. The split yielded 30,327 training and 7,582 test observations. |
| Fitted preprocessing | Numerical values pass through. Categorical values use one-hot encoding with the first category dropped. The encoder is fitted inside the model pipeline. |

## Model development and selection

The study compared linear regression with XGBoost and LightGBM. XGBoost and LightGBM were tuned by grid search using three-fold cross-validation on the training split. Mean absolute error (MAE) was the primary selection criterion because it measures error in minutes. The held-out set was reserved for final evaluation.

The full LightGBM model had a cross-validation MAE of **3.0552 minutes**. Feature ablation and reduced-feature experiments showed that a nine-feature configuration reached **3.0306 minutes**. The difference is 0.0246 minutes, small relative to the variation across cross-validation folds. The application uses the original 16-feature model to retain operationally relevant inputs for inspection and explanation, although some add little predictive value.

## Model performance comparison

Results on the same 7,582 held-out observations. MAE and RMSE are in minutes.

| Model | MAE ↓ | RMSE ↓ | R² ↑ |
| --- | ---: | ---: | ---: |
| Linear regression | 4.7029 | 5.9089 | 0.6073 |
| Tuned XGBoost | 3.1127 | 3.8716 | 0.8314 |
| **Tuned LightGBM** | **3.0228** | **3.7602** | **0.8410** |

Tuned LightGBM reduced held-out MAE by **35.72%** relative to linear regression.

## Custom LIME implementation

LIME builds 5,000 local samples using seed 42. Each feature is sampled independently with replacement from its empirical training values, and the first sample is set to the delivery being explained. The local representation standardizes numerical features with training statistics and codes categorical matches as 1 and mismatches as 0. A Gaussian kernel of width 3.0 weights the samples by Euclidean distance. A weighted linear surrogate then fits the LightGBM predictions.

The dashboard displays the signed surrogate coefficients and weighted local R², which measures how well the surrogate fits the model in the sampled neighbourhood. Mean fidelity was **0.4518** across the 30 primary evaluation observations and **0.4494** across the extended set of 50.

| Fidelity interpretation | Weighted local R² | 30 (primary) | 50 (extended) |
| --- | --- | ---: | ---: |
| Poor | R² ≤ 0.50 | 21 | 37 |
| Moderate | 0.50 < R² < 0.70 | 9 | 13 |
| Good or excellent | R² ≥ 0.70 | 0 | 0 |

## Exact SHAP implementation

Exact SHAP enumerates all **65,536 coalitions** of the 16 original features. For each coalition, it keeps the included features at their input values and fills the remaining features from 50 fixed training background rows. It averages the resulting LightGBM predictions and combines coalition differences using factorial Shapley weights. Coalitions are evaluated in batches of 1,024.

The mean LightGBM prediction over the background rows was **26.8212 minutes**. The 16 contributions add to that baseline to reconstruct the delivery prediction. The maximum absolute reconstruction error was **7.82 × 10⁻¹⁴ minutes** in the primary evaluation of 30 observations and **9.24 × 10⁻¹⁴ minutes** across all 50.

## LIME–SHAP comparison methodology and results

The comparison ranks LIME coefficients and SHAP contributions separately by absolute magnitude. **Feature agreement** is the number of shared top-three features divided by three. **Directional agreement** is the fraction of eligible features whose signs match. A feature is eligible if it is shared and categorical, has both matching and differing values in the SHAP background, and has a magnitude greater than `10⁻¹⁰` in both explanations. The dashboard displays **N/A** when no feature qualifies.

The primary evaluation uses the first 30 observations of a random 50-row sample from the held-out test set (seed 42). The remaining 20 are retained as a supplementary evaluation. The extended results below include all 50 observations.

| Metric | 30 (primary) | 50 (extended) |
| --- | ---: | ---: |
| Mean LIME fidelity | 0.4518 | 0.4494 |
| Median LIME fidelity | 0.4741 | 0.4625 |
| Mean SHAP reconstruction error (min) | 2.30 × 10⁻¹⁴ | 2.45 × 10⁻¹⁴ |
| Median SHAP reconstruction error (min) | 2.31 × 10⁻¹⁴ | 2.13 × 10⁻¹⁴ |
| Mean feature agreement | 51.11% | 47.33% |
| Median feature agreement | 66.67% | 33.33% |
| Directional agreement (applicable cases) | 100% (26/30) | 100% (42/50) |
| Undefined directional agreement | 4 cases | 8 cases |

The representative cases from the primary evaluation are observations 16034 (best available combination of fidelity and agreement), 16473 (lowest fidelity), and 33838 (no shared top-three features). The notebook also includes a five-seed LIME stability experiment.

## System architecture and deployment

```mermaid
flowchart LR
    Browser["FoodCat dashboard"] <-->|Dashboard and JSON| API
    subgraph EC2["Amazon EC2 with Gunicorn and systemd"]
        Release["Release installer"]
        API["Flask gateway"]
        Model["Fitted preprocessing and LightGBM"]
        LIME["Custom LIME"]
        SHAP["Exact SHAP"]
        Compare["LIME–SHAP comparison"]
        API --> Model
        API --> LIME
        API --> SHAP
        API --> Compare
        LIME --> Model
        SHAP --> Model
        Release -->|Start or switch service| API
    end
    Actions["GitHub Actions"] -->|Upload tested release ZIP| S3["Amazon S3"]
    Actions -->|Run Command| SSM["AWS Systems Manager"]
    SSM -->|Run deployment script| Release
    S3 -->|Release ZIP| Release
```

GitHub Actions runs tests and security checks, verifies the packaged application, and publishes the release to S3. Systems Manager installs the candidate on EC2 and checks it before switching the live release. The gateway exposes `/health` and `/api/version` for deployment verification. The production runtime uses one Gunicorn application worker with four request threads and one active SHAP calculation at a time.

## Local installation

Use 64-bit Python 3.12. LightGBM uses the system OpenMP runtime. On macOS, install `libomp` with Homebrew. On Linux, install your distribution's `libgomp` package if LightGBM reports that it is missing. [LightGBM installation notes](https://pypi.org/project/lightgbm/4.6.0/#installation)

On Linux or macOS:

```bash
python3.12 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
python run_local.py
```

On Windows PowerShell:

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe run_local.py
```

Open [http://127.0.0.1:8000](http://127.0.0.1:8000). The repository includes the fitted pipeline and explanation artifacts needed by the application.

For development checks, install `requirements-dev.txt` and run `python -m pytest -rs`. With Node.js installed, run `node --test tests/test_*_view.js`. Checks that depend on private verification exports skip when those exports are unavailable.

## Reproducing the ML experiments

The experiments were conducted in Kaggle Notebooks. The following files accompany the academic project submission and are not part of this public repository:

- `foodcat-explainable-delivery-time-prediction.ipynb`: the complete experimental notebook, including the revised 30-observation evaluation and extended 50-observation results.
- `foodcat_experiment_results.zip`: exported model comparisons, feature ablation, explanation evaluation, representative cases and seed stability results.
- `foodcat_ml_artifacts.zip`: saved model and explainer artifacts.
- `zomato_dataset.csv`: the original dataset, also available from the [Kaggle dataset page](https://www.kaggle.com/datasets/saurabhbadole/zomato-delivery-operations-analytics-dataset).

To reproduce the experiments, import the submitted notebook into Kaggle, attach the linked dataset and run the cells sequentially. The notebook reads the dataset from `/kaggle/input/` and writes outputs to `/kaggle/working/`. If the dataset attachment has a different path, adjust the input path accordingly. The exact SHAP evaluation is computationally intensive.

Running the dashboard does not require rerunning the notebook or retraining the model. The fitted runtime artifacts are already included in `ml_artifacts/`.

## Repository structure

| Path | Purpose |
| --- | --- |
| [`foodcat/`](foodcat/) | Flask gateway, inference, LIME, SHAP, and comparison modules |
| [`web/`](web/) | Dashboard, fictional scenarios, charts, styles, and branding |
| [`ml_artifacts/`](ml_artifacts/) | Fitted model, feature metadata, explanation artifacts, and export metadata |
| [`tests/`](tests/) | Python and JavaScript checks |
| [`deploy/`](deploy/) | Release packaging, production startup, installation, and smoke tests |
| [`.github/workflows/`](.github/workflows/) | CI/CD pipeline |
| [`run_local.py`](run_local.py) | Local application entry point |

## Model and explanation limitations

- **Input coverage.** Individually valid inputs can form combinations rarely seen during training. The reported predictive scores describe one random hold-out split. Performance in other regions, periods or delivery conditions remains unmeasured.
- **Input availability.** The estimate requires a known pickup delay and uses great-circle distance. It provides a point estimate in minutes.
- **LIME fidelity.** A low weighted local R² limits confidence in the surrogate coefficients. Independent perturbations can break relationships between features.
- **SHAP background and execution time.** Attributions depend on the chosen background sample. Exact enumeration can take considerably longer than prediction or LIME, and its runtime varies with the host.
- **Interpretation.** LIME coefficients describe the fitted local surrogate. SHAP values are additive contributions relative to a background baseline. Agreement summarizes rank overlap and eligible sign matches. Claims about prediction correctness, explanation quality, or causal effects require separate evidence.

## Contributors and references

**Shahrukh Saqib** — project author.
**Muhammad Hamza** — project contributor.

- [Zomato Delivery Operations Analytics Dataset](https://www.kaggle.com/datasets/saurabhbadole/zomato-delivery-operations-analytics-dataset)
- Haider, S. Machine Learning — Course Notes. Institute of Business Administration (IBA), Karachi. Chapters 19 and 20. (https://sajjadhaider.iba.edu.pk/ml/)
