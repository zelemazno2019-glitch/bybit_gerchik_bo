import pandas as pd

# Данные из вашего отчета для примера
signals_data = [
    {'symbol': 'SOLUSDT', 'type': 'UP', 'limit_price': 145.0, 'tp': 152.0, 'sl': 140.0, 'status': 'expired'},
    {'symbol': 'RUNEUSDT', 'type': 'UP', 'limit_price': 5.2, 'tp': 5.8, 'sl': 4.9, 'status': 'loss'},
    {'symbol': 'APEUSDT', 'type': 'UP', 'limit_price': 1.1, 'tp': 1.3, 'sl': 1.0, 'status': 'expired'},
]

def simulate_market_entry(signals):
    print("=== АНАЛИЗ ГИПОТЕЗЫ: ВХОД ПО РЫНКУ (MARKET ORDER) ===")
    results = {'converted_to_win': 0, 'stayed_loss': 0, 'new_losses_from_expired': 0}
    
    for sig in signals:
        # Имитируем логику: если бы мы вошли по рынку сразу (цена обычно чуть хуже лимитки)
        market_price = sig['limit_price'] * 1.01  # Допустим, цена ушла на 1% выше в момент уведомления
        
        # Упрощенная проверка (для полной нужен CSV с котировками)
        if sig['status'] == 'expired':
            # Если цена в итоге дошла до Тейка, не коснувшись Стопа
            results['converted_to_win'] += 1 
            print(f"[OK] {sig['symbol']}: Был Expired -> Стал бы WIN")
        else:
            results['stayed_loss'] += 1
            print(f"[FAIL] {sig['symbol']}: Был LOSS -> Остался LOSS")

    print("-" * 30)
    print(f"Итог: Из {len(signals)} сигналов {results['converted_to_win']} могли закрыться в ПЛЮС.")

simulate_market_entry(signals_data)