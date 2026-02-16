import sqlite3
import pandas as pd

def run_super_analysis():
    db_name = "marketdata.sqlite"
    conn = sqlite3.connect(db_name)
    
    query = "SELECT symbol, trend, signal_candle_ts FROM signals"
    all_signals = pd.read_sql_query(query, conn)
    
    # Варианты тейков для проверки (при SL = 1%)
    take_profits = [1, 2, 3, 5]
    results_table = {tp: {'win': 0, 'loss': 0} for tp in take_profits}
    
    max_moves = [] # Список всех максимальных движений в сторону реверса

    print(f"Глубокий анализ {len(all_signals)} сигналов...")

    for _, sig in all_signals.iterrows():
        # Цена входа (рыночная)
        query_entry = f"SELECT close FROM candles_1m WHERE symbol='{sig['symbol']}' AND ts={sig['signal_candle_ts']}"
        entry_res = pd.read_sql_query(query_entry, conn)
        if entry_res.empty: continue
        entry_p = entry_res.iloc[0]['close']
        
        is_bot_up = sig['trend'].upper() == 'UP'
        
        # Загружаем свечи на 24 часа вперед (1440 минут)
        query_c = f"""
            SELECT high, low FROM candles_1m 
            WHERE symbol='{sig['symbol']}' AND ts > {sig['signal_candle_ts']} 
            ORDER BY ts ASC LIMIT 1440
        """
        future = pd.read_sql_query(query_c, conn)
        if future.empty: continue

        # 1. Считаем максимальное движение в сторону РЕВЕРСА (без ограничений)
        if is_bot_up: # Бот UP -> Мы в шорте, профит вниз
            m_move = ((entry_p - future['low'].min()) / entry_p) * 100
        else: # Бот DOWN -> Мы в лонге, профит вверх
            m_move = ((future['high'].max() - entry_p) / entry_p) * 100
        max_moves.append(max(0, m_move))

        # 2. Проверяем разные сценарии TP/SL
        sl_level = 1.0 # Фикс стоп 1%
        
        for tp in take_profits:
            outcome = "loss"
            # Определяем уровни цен для этого сценария
            if is_bot_up: # Шорт
                tp_price = entry_p * (1 - tp/100)
                sl_price = entry_p * (1 + sl_level/100)
                for _, c in future.iterrows():
                    if c['low'] <= tp_price: outcome = "win"; break
                    if c['high'] >= sl_price: outcome = "loss"; break
            else: # Лонг
                tp_price = entry_p * (1 + tp/100)
                sl_price = entry_p * (1 - sl_level/100)
                for _, c in future.iterrows():
                    if c['high'] >= tp_price: outcome = "win"; break
                    if c['low'] <= sl_price: outcome = "loss"; break
            
            results_table[tp][outcome] += 1

    # --- ВЫВОД РЕЗУЛЬТАТОВ ---
    print("\n" + "="*50)
    print("📈 ТАБЛИЦА ЭФФЕКТИВНОСТИ РЕВЕРСА (SL = 1%)")
    print("="*50)
    print(f"{'TP %':<10} | {'WIN':<8} | {'LOSS':<8} | {'Винрейт':<10} | {'Мат. Ожидание'}")
    print("-" * 55)
    
    for tp in take_profits:
        w = results_table[tp]['win']
        l = results_table[tp]['loss']
        wr = (w / (w + l)) * 100 if (w+l) > 0 else 0
        # Мат ожидание: (Win% * TP) - (Loss% * SL)
        ev = (wr/100 * tp) - ((1 - wr/100) * sl_level)
        print(f"{tp:<10}% | {w:<8} | {l:<8} | {wr:<10.2f}% | {ev:+.3f}")

    print("\n" + "="*50)
    print("🚀 ПОТЕНЦИАЛ ДВИЖЕНИЯ (Скрытая прибыль)")
    print("="*50)
    avg_max = sum(max_moves) / len(max_moves) if max_moves else 0
    print(f"Среднее макс. движение в сторону реверса: {avg_max:.2f}%")
    print(f"Сделок, где цена уходила > 3%: {len([m for m in max_moves if m > 3])}")
    print(f"Сделок, где цена уходила > 5%: {len([m for m in max_moves if m > 5])}")
    
    conn.close()

if __name__ == "__main__":
    run_super_analysis()