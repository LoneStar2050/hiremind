"""Train the LightGBM ranker from logged clicks/applies.  Run:  python -m scripts.train_ranker"""
from app.workers.tasks import train_ranker_task

if __name__ == "__main__":
    print(train_ranker_task())
