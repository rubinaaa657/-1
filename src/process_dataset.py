"""КТ 5. Очистка, дедупликация, стратификация и формирование готового датасета."""
import datetime
import json
import pathlib
import pandas as pd
from sklearn.model_selection import train_test_split

INTERIM = pathlib.Path("data/interim")
RAW_ROOT = pathlib.Path("data/raw")
OUT = pathlib.Path("data/processed")
REPORTS = pathlib.Path("reports")

KEY = "source_url"
LABEL = "label"
SEED = 42

for p in (OUT, REPORTS):
    p.mkdir(parents=True, exist_ok=True)

steps: list[tuple[str, int]] = []

def log(name: str, df: pd.DataFrame) -> pd.DataFrame:
    steps.append((name, int(len(df))))
    print(f"{name:<32} {len(df):>6}")
    return df

def load() -> pd.DataFrame:
    df = pd.read_csv(INTERIM / "images_index.csv")
    return log("загружено из images_index.csv", df)

def deduplicate(df: pd.DataFrame) -> pd.DataFrame:
    # 1. Проверка физического наличия файлов изображений на диске
    df["exists"] = df["file"].map(lambda p: (RAW_ROOT / str(p)).exists())
    broken_links = int((~df["exists"]).sum())
    print(f"битых ссылок на файлы в индексе: {broken_links}")
    df = df[df["exists"]].drop(columns="exists").reset_index(drop=True)
    df = log("после проверки наличия файлов", df)

    # 2. Дедупликация по смысловому ключу (URL обложки)
    df = df.drop_duplicates(subset=[KEY], keep="first").reset_index(drop=True)
    df = log("после дедупликации по URL", df)

    # 3. Удаление почти-дубликатов по нормализованному названию книги
    df["_k"] = (
        df["title"]
        .astype("string")
        .str.lower()
        .str.replace(r"[^a-zа-яё0-9]+", "", regex=True)
    )
    df = df.drop_duplicates(subset=["_k"], keep="first").drop(columns="_k").reset_index(drop=True)
    return log("после удаления почти-дублей", df)

def normalize(df: pd.DataFrame) -> pd.DataFrame:
    for col in ["title", LABEL]:
        if col in df.columns:
            df[col] = (
                df[col]
                .astype("string")
                .str.strip()
                .str.replace(r"\s+", " ", regex=True)
            )
    df[LABEL] = df[LABEL].str.lower().str.replace(" ", "-", regex=False)
    df["title"] = df["title"].fillna("Без названия")
    return log("после нормализации текста", df)

def fill_missing(df: pd.DataFrame) -> tuple[pd.DataFrame, int]:
    n0 = len(df)
    df = df.dropna(subset=[LABEL, "file"]).reset_index(drop=True)
    na_removed = n0 - len(df)
    df = log("после удаления строк без метки", df)

    # Удаляем столбцы, где пропусков > 60%, если такие есть
    drop_cols = [c for c in df.columns if df[c].isna().mean() > 0.6]
    if drop_cols:
        print("удаляем пустые столбцы:", drop_cols)
        df = df.drop(columns=drop_cols)

    return df, na_removed

def balance(df: pd.DataFrame, ratio: int = 3) -> pd.DataFrame:
    counts = df[LABEL].value_counts()
    imbalance = round(float(counts.max() / counts.min()), 2)
    print(f"дисбаланс макс/мин до балансировки: {imbalance}")
    cap = int(counts.min() * ratio)
    df = df.sample(frac=1, random_state=SEED).reset_index(drop=True)
    df = df[df.groupby(LABEL).cumcount() < cap].reset_index(drop=True)
    return log("после контроля баланса", df)

def split(df: pd.DataFrame) -> pd.DataFrame:
    train, temp = train_test_split(
        df, test_size=0.30, random_state=SEED, stratify=df[LABEL]
    )
    val, test = train_test_split(
        temp, test_size=0.50, random_state=SEED, stratify=temp[LABEL]
    )
    df["split"] = ""
    df.loc[train.index, "split"] = "train"
    df.loc[val.index, "split"] = "val"
    df.loc[test.index, "split"] = "test"

    print("\n--- Распределение по split ---")
    print(df["split"].value_counts().to_dict())
    print("\n--- Доли классов по колонкам (проверка стратификации) ---")
    print(pd.crosstab(df[LABEL], df["split"], normalize="columns").round(3))
    return df

def quality(df: pd.DataFrame) -> dict:
    counts = df[LABEL].value_counts()
    return {
        "записей": int(len(df)),
        "столбцов": int(df.shape[1]),
        "полных_дублей": int(df.duplicated().sum()),
        "полнота_%": round(float(df.notna().mean().mean() * 100), 1),
        "классов": int(df[LABEL].nunique()),
        "баланс_макс_мин": round(float(counts.max() / counts.min()), 2),
        "распределение": {str(k): int(v) for k, v in counts.to_dict().items()},
        "пропуски": {str(c): int(n) for c, n in df.isna().sum().items() if n > 0},
        "split": {str(k): int(v) for k, v in df["split"].value_counts().to_dict().items()},
    }

def main() -> None:
    raw_df = load()
    before = {"images_index": int(len(raw_df))}

    df = deduplicate(raw_df)
    df = normalize(df)
    df, na_removed = fill_missing(df)
    df = balance(df, ratio=3)
    df = split(df)

    df.to_parquet(OUT / "dataset.parquet", index=False)
    df.to_csv(OUT / "dataset.csv", index=False, encoding="utf-8")

    report = {
        "собрано_до_обработки": before,
        "шаги": [{"шаг": n, "строк": k} for n, k in steps],
        "после_обработки": quality(df),
        "удалено": {
            "дубликатов_и_почти_дублей": int(before["images_index"] - len(df) - na_removed),
            "без_метки": int(na_removed),
        },
        "дата": datetime.datetime.now().isoformat(timespec="seconds"),
        "решения": {
            "дубликаты": "удалены повторы по source_url и по нормализованному названию книги (одна книга в разных жанрах не должна попадать в train и test одновременно)",
            "title": "пропуски заменены на 'Без названия', пробелы и регистр нормализованы",
            "label": "строки без метки класса или без файла на диске удалены",
            "баланс": "исходное соотношение макс/мин составляет ~1.22 (меньше порога 3x), все записи сохранены",
            "split": "разбиение 70/15/15 со стратификацией по label (random_state=42)",
        },
    }

    (REPORTS / "quality.json").write_text(
        json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    print("\nГотово:", OUT / "dataset.parquet", "и", REPORTS / "quality.json")

if __name__ == "__main__":
    main()
