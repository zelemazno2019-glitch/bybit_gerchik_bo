import sqlite3
import pandas as pd

def run_deep_analysis():
    db_name = "marketdata.sqlite"
    conn = sqlite3.connect(db_name)
    
    # Берем ВСЕ закрытые сигналы (win, loss, expired)
    query = "SELECT symbol, trend, signal_candle_ts, sl, tp, status FROM signals WHERE status IN ('win', 'loss', 'expired')"
    all_signals = pd.read_sql_query(query, conn)
    
    analysis = []

    for _, sig in all_signals.iterrows():
        # Цена входа по рынку
        query_entry = f"SELECT close FROM candles_1m WHERE symbol='{sig['symbol']}' AND ts={sig['signal_candle_ts']}"
        entry_res = pd.read_sql_query(query_entry, conn)
        if entry_res.empty: continue
        
        entry_p = entry_res.iloc[0]['close']
        
        # Моделируем движение цены
        query_c = f"SELECT high, low FROM candles_1m WHERE symbol='{sig['symbol']}' AND ts > {sig['signal_candle_ts']} ORDER BY ts ASC"
        future = pd.read_sql_query(query_c, conn)
        
        max_dist = 0 # Максимальный профит в %
        final_res = "unknown"
        
        for _, c in future.iterrows():
            if sig['trend'].upper() == 'UP':
                move = ((c['high'] - entry_p) / entry_p) * 100
                max_dist = max(max_dist, move)
                if c['high'] >= sig['tp']: final_res = "win"; break
                if c['low'] <= sig['sl']: final_res = "loss"; break
            else: # DOWN
                move = ((entry_p - c['low']) / entry_p) * 100
                max_dist = max(max_dist, move)
                if c['low'] <= sig['tp']: final_res = "win"; break
                if c['high'] >= sig['sl']: final_res = "loss"; break
        
        analysis.append({'max_profit_pct': max_dist, 'res': final_res})

    df = pd.DataFrame(analysis)
    
    print(f"--- ГЛУБОКИЙ АНАЛИЗ ({len(df)} сделок) ---")
    print(f"Средний 'заход в плюс' перед стопом: {df[df['res']=='loss']['max_profit_pct'].mean():.2f}%")
    print(f"Сделок, которые давали +1% прибыли, но закрылись в убыток: {len(df[(df['res']=='loss') & (df['max_profit_pct'] > 1)])}")
    
    conn.close()

if __name__ == "__main__":
    run_deep_analysis()