import pandas as pd

df = pd.read_csv("bus_schedule.csv")         

df["timing"] = pd.to_numeric(df["timing"], errors="coerce")

df_filtered = df[df["timing"] <= 28000].copy()

df_filtered = df_filtered.dropna(subset=["timing"])

df_filtered.to_csv("bus_schedule_filtered.csv", index=False)

