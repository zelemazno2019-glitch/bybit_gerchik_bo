import sqlite3
import pandas as pd

def run_backtest():
    db_name = "marketdata.sqlite"
    conn = sqlite3.connect(db_name)
    
    # 1. Загружаем все EXPIRED сигналы
    query_signals = "SELECT id, symbol, trend, signal_candle_ts, sl, tp FROM signals WHERE status = 'expired'"
    expired_signals = pd.read_sql_query(query_signals, conn)
    
    if expired_signals.empty:
        print("Expired сигналов не найдено.")
        return

    results = {"win": 0, "loss": 0, "still_unknown": 0}
    print(f"Начинаю анализ {len(expired_signals)} сигналов...\n")

    for _, sig in expired_signals.iterrows():
        # Получаем цену входа (Close свечи сигнала)
        query_entry = f"SELECT close FROM candles_1m WHERE symbol='{sig['symbol']}' AND ts={sig['signal_candle_ts']}"
        entry_res = pd.read_sql_query(query_entry, conn)
        
        if entry_res.empty:
            results["still_unknown"] += 1
            continue
            
        market_entry_price = entry_res.iloc[0]['close']
        
        # Загружаем все свечи ПОСЛЕ сигнала для проверки TP/SL
        query_candles = f"""
            SELECT high, low FROM candles_1m 
            WHERE symbol='{sig['symbol']}' AND ts > {sig['signal_candle_ts']} 
            ORDER BY ts ASC
        """
        future_candles = pd.read_sql_query(query_candles, conn)
        
        outcome = "unknown"
        for _, candle in future_candles.iterrows():
            if sig['trend'].upper() == 'UP':
                if candle['high'] >= sig['tp']:
                    outcome = "win"
                    break
                if candle['low'] <= sig['sl']:
                    outcome = "loss"
                    break
            else: # DOWN
                if candle['low'] <= sig['tp']:
                    outcome = "win"
                    break
                if candle['high'] >= sig['sl']:
                    outcome = "loss"
                    break
        
        if outcome == "win":
            results["win"] += 1
        elif outcome == "loss":
            results["loss"] += 1
        else:
            results["still_unknown"] += 1

    conn.close()

    print("--- РЕЗУЛЬТАТЫ ГИПОТЕЗЫ (ВХОД ПО РЫНКУ) ---")
    print(f"Всего проанализировано: {len(expired_signals)}")
    print(f"Стали бы WIN: {results['win']} ({(results['win']/len(expired_signals))*100:.1f}%)")
    print(f"Стали бы LOSS: {results['loss']} ({(results['loss']/len(expired_signals))*100:.1f}%)")
    print(f"Недостаточно данных (активны или нет истории): {results['still_unknown']}")
    
    total_decided = results['win'] + results['loss']
    if total_decided > 0:
        print(f"\nЧистый винрейт на вошедших сделках: {(results['win']/total_decided)*100:.1f}%")

if __name__ == "__main__":
    run_backtest()