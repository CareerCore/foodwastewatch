## FoodWasteWatch

Daily Demand Forecasting & Perishable Purchase Planning
Built for Saffron & Cedar Kitchens


## 📌 Project Overview

FoodWasteWatch is an AI-assisted inventory planning platform that helps kitchen and store managers decide how much perishable stock to order. It forecasts daily demand, recommends purchase quantities with a configurable safety cushion, highlights potentially wasteful orders before purchase, and records both leftovers and stock run-outs after service.

The platform is designed around the day-to-day purchasing cycle: plan orders, review risk, record actual results, and use the growing operational history to keep recommendations aligned with the way the kitchens work.

## 🧭 How the Platform Works

FoodWasteWatch brings the main inventory-planning tasks together in one workflow:
1.	Plan daily purchases — choose a date and outlet format to receive category-level demand forecasts, suggested order quantities, and expected leftovers.
2.	Plan the week ahead — use the weekly purchase sheet to review daily totals or inspect forecast demand, safety cushion, and expected leftovers category by category.
3.	Check waste risk before ordering — review a Low, Medium, or High risk indication, its probabilities, and expected leftover units before committing to a planned purchase.
4.	Review completed shifts — enter actual operating figures to classify waste and estimate leftover quantities after service.
5.	Log daily results — record purchases, sales, waste, waste reasons, and units short. The log keeps both surplus and run-outs visible.
6.	Track performance and improve planning — use the Overview and Insights screens to follow demand and waste patterns. As daily logs accumulate, they add to the client's operating history; eligible periodic refreshes update the client-specific models, while recent run-out patterns can adjust the ordering cushion.

The platform keeps pre-purchase planning separate from end-of-day review: forecasts made before an order use information available at that point, while completed-shift figures are used for after-service analysis.



## ⚙️ Technology

•	Python for application logic, data validation, and      command-line tools
•	scikit-learn Random Forest for demand and waste-related predictions
•	pandas & NumPy for data preparation and metrics
•	FastAPI for the web service and JSON API
•	HTML, CSS, JavaScript & Chart.js for the browser interface and charts


## 🖥️ Application at a Glance

## Overview	
Reliability cards, category performance, outlet facts, and recent trends
## Daily Purchase Sheet	
Suggested quantities for every food category on a selected date
## Weekly Purchase Sheet	
Weekly order totals and detailed demand, cushion, and leftover estimates
## Waste Risk Check	
Early risk guidance for a planned purchase
## End-of-Day Review	
Post-service waste classification and leftover estimate
## Daily Waste Log	
Records purchases, sales, waste, and units short for future learning
## Insights	
Charts for outlet, category, weekday, and weekly patterns
## Admin Client Setup	
Client data onboarding, service-level settings, evaluation, and refresh controls


## Overview

![Overview](./docs/images/Overview.png)

## Daily Purchase Sheet

![Daily Purchase Sheet](./docs/images/Daily_Purchase_Sheet.png)
## Weekly Purchase Sheet Summarized

![Weekly Purchase Sheet Summarized](./docs/images/Weekly_Purchase_Sheet_Summarized.png)
![Weekly Purchase Sheet Summarized](./docs/images/Weekly%20Purchase%20Sheet%20Summarized.png)
## Weekly Purchase Sheet Detailed

![Weekly Purchase Sheet Detailed](./docs/images/Weekly_Purchase_Sheet_Detailed.png)
![Weekly Purchase Sheet Detailed](./docs/images/Weekly%20Purchase%20Sheet%20Detailed.png)
## Waste Risk Check

![Waste Risk Check](./docs/images/Waste_Risk_Check.png)
![Waste Risk Check](./docs/images/Waste%20Risk%20Check.png)
## End-of-Day Review

![End-of-Day Review](./docs/images/End-of-Day_Review.png)
![End-of-Day Review](./docs/images/End%20Of%20Day%20Review.png)
## Daily Waste Log

![Daily Waste Log](./docs/images/Daily_Waste_Log.png)
![Daily Waste Log](./docs/images/Daily%20Shift%20Waste%20Log.png)
## Insights

![Insights](./docs/images/Insights.png)
 
## Admin Overview

![Admin Overview](./docs/images/Admin_Overview.png)
![Admin Overview](./docs/images/Admin%20Overview.png)
## Admin Client Setup

![Admin Client Setup](./docs/images/Admin_Client_Setup.png)
![Admin Client Setup](./docs/images/Admin%20Client%20Setup.png)
## 📊 Data & Evaluation Snapshot

The supplied project data includes:

•	Base records: 8,000 daily records covering 1 January–31 December 2025.

•	Saffron & Cedar Kitchens history: 8,736 daily records across 364 operating days, covering 24 November 2025–22 November 2026.

On the most recent 91 unseen days (2,184 rows) of the client's 52-week records, at an 80% service level, the measured results were:

## Measure:	Result

Demand accuracy:	89.9%
Orders covering demand:	81.6% of days
Typical daily demand forecast error:	About 10.7 units

The client-specific demand model is evaluated against held-out operating history, and its performance is reviewed as the available history grows.

## 🚀 Run the Application

Requirements: Python 3.10+

pip install -r requirements.txt
python main.py serve

Then open http://127.0.0.1:8000 in your browser. Pre-trained base models and the supplied Saffron & Cedar Kitchens client models are included, so model training is not required for the standard run.

## 📁 Project Structure

foodwastewatch/
├── README.md                   # Project overview and quick start
├── TECHNICAL.md                # Detailed developer documentation
├── main.py                     # CLI: serve, onboard, refresh, verify
├── requirements.txt            # Runtime dependencies
├── data/                       # Client data, dictionary, and samples
├── foodwastewatch/             # Core application and prediction logic
├── models/                     # Base models and client adapters
├── reports/                    # Evaluation and learning-curve results
└── web/                        # Browser interface and charts

## 🔄 Continuous Client Learning

Every saved daily log contributes operational information such as purchases, sales, waste, and units short. This history supports ongoing client personalisation:

•	Recent run-out patterns can nudge the safety cushion to better reflect actual demand.

•	When the refresh conditions are met, new logged days are incorporated into the client's history and the client-specific model layers are refreshed.

•	Updated performance is checked against unseen historical records as part of the refresh process.

This allows purchase recommendations to evolve as Saffron & Cedar Kitchens' operating data grows.

## 📚 Further Documentation

This README provides the project overview and explains the day-to-day workflow. For the full architecture, data schema, feature controls, model specifications, client adaptation, verification process, API endpoints, CLI commands, and reproducibility details, see TECHNICAL.md.

## 📜 License

This project is open-source and free to use for educational purposes.