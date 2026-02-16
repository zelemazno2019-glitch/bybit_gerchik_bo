import sqlite3
import pandas as pd

def run_reverse_analysis():
    db_name = "marketdata.sqlite"
    conn = sqlite3.connect(db_name)
    
    # Загружаем сигналы
    query = "SELECT symbol, trend, signal_candle_ts FROM signals"
    all_signals = pd.read_sql_query(query, conn)
    
    analysis = []
    
    print(f"Анализирую {len(all_signals)} сделок с реверсом и 1% лимитами...")

    for _, sig in all_signals.iterrows():
        # Цена входа (рыночная в момент сигнала)
        query_entry = f"SELECT close FROM candles_1m WHERE symbol='{sig['symbol']}' AND ts={sig['signal_candle_ts']}"
        entry_res = pd.read_sql_query(query_entry, conn)
        if entry_res.empty: continue
        entry_p = entry_res.iloc[0]['close']
        
        # Настройка РЕВЕРСА (меняем направление)
        # Если бот сказал UP, мы ставим Тейк внизу (-1%), Стоп вверху (+1%)
        is_bot_up = sig['trend'].upper() == 'UP'
        my_tp = entry_p * 0.99 if is_bot_up else entry_p * 1.01
        my_sl = entry_p * 1.01 if is_bot_up else entry_p * 0.99
        
        query_c = f"SELECT high, low FROM candles_1m WHERE symbol='{sig['symbol']}' AND ts > {sig['signal_candle_ts']} ORDER BY ts ASC"
        future = pd.read_sql_query(query_c, conn)
        
        outcome = "unknown"
        max_drawdown = 0 # Как далеко цена ушла В СТОРОНУ НАШЕГО СТОПА
        
        for _, c in future.iterrows():
            # Расчет просадки (максимальное движение к стопу)
            if is_bot_up: # Мы в шорте (DOWN)
                current_drawdown = ((c['high'] - entry_p) / entry_p) * 100
                if c['low'] <= my_tp: outcome = "win"; break
                if c['high'] >= my_sl: outcome = "loss"; break
            else: # Мы в лонге (UP)
                current_drawdown = ((entry_p - c['low']) / entry_p) * 100
                if c['high'] >= my_tp: outcome = "win"; break
                if c['low'] <= my_sl: outcome = "loss"; break
            
            max_drawdown = max(max_drawdown, current_drawdown)

        analysis.append({'res': outcome, 'drawdown': max_drawdown})

    df = pd.DataFrame(analysis)
    
    wins = len(df[df['res'] == 'win'])
    losses = len(df[df['res'] == 'loss'])
    
    print("\n" + "="*40)
    print("🔄 РЕЗУЛЬТАТЫ РЕВЕРС-СТРАТЕГИИ (1% TP / 1% SL)")
    print("="*40)
    print(f"Побед (WIN): {wins}")
    print(f"Поражений (LOSS): {losses}")
    if (wins + losses) > 0:
        print(f"Винрейт: {(wins / (wins + losses)) * 100:.2f}%")
    
    print("\n📊 АНАЛИЗ ПРОСАДКИ (На сколько цена уходила ПРОТИВ нас):")
    print(f"Средняя просадка в убыточных сделках: {df[df['res']=='loss']['drawdown'].mean():.2f}%")
    print(f"Максимальная просадка: {df['drawdown'].max():.2f}%")
    
    # Сколько сделок ушли за 2% или 3%?
    print(f"Сделок с просадкой > 2%: {len(df[df['drawdown'] > 2])}")
    print(f"Сделок с просадкой > 5%: {len(df[df['drawdown'] > 5])}")

    conn.close()

if __name__ == "__main__":
    run_reverse_analysis()