"""Session-scoped CCXT spot exchange connection."""
def exchange(runtime, configuration=None):
    try:
        import ccxt
    except ImportError:
        raise ValueError('Borsa bağlantısı için ccxt modülünü Kurulum.bat ile kur') from None
    config = configuration or runtime.store.setting('exchange', {'id': 'binance', 'sandbox': True})
    name = config.get('id', 'binance')
    if name not in ('binance', 'kraken', 'coinbase'):
        raise ValueError('Desteklenen borsalar Binance, Kraken ve Coinbase')
    client = getattr(ccxt, name)({'apiKey': runtime.keys.get('exchange_key', ''), 'secret': runtime.keys.get('exchange_secret', ''), 'enableRateLimit': True, 'timeout': 30000, 'options': {'defaultType': 'spot'}})
    if config.get('sandbox', True):
        client.set_sandbox_mode(True)
    return client


def order(runtime, job):
    from decimal import Decimal
    data = job['payload']
    if data.get('retry_of'):
        receipt=runtime.store.setting('order.'+data['retry_of'])
        if receipt:
            runtime.store.set_setting('order.'+job['id'],receipt)
            runtime.store.event(job['id'],'Önceki emir sonucu kullanıldı')
            return receipt
    symbol = str(data['symbol'])
    side = data['side']
    quantity = Decimal(str(data['amount']))
    if side not in ('buy', 'sell') or not quantity.is_finite() or quantity <= 0:
        raise ValueError('Alım/satım yönü ve pozitif miktar gerekli')
    client = exchange(runtime)
    client.load_markets()
    if not client.market(symbol).get('spot'):
        raise ValueError('Bu sürümde yalnızca spot emir desteklenir')
    mode = runtime.store.setting('exchange', {}).get('sandbox', True)
    action = {'exchange': client.id, 'sandbox': mode, 'symbol': symbol, 'side': side, 'amount': str(quantity)}
    if not runtime.permission(job['id'], 'exchange_order', action):
        return {'denied': True}
    # Never automatically retry a financial POST after an uncertain network result.
    runtime.store.event(job['id'], 'Spot emir gönderiliyor. Bağlantı hatasında tekrar göndermeden borsa emirlerini kontrol et.')
    params = {'newClientOrderId': 'workspace' + job['id'][:24]} if client.id == 'binance' else {}
    result = client.create_order(symbol, 'market', side, float(quantity), None, params)
    receipt={key: result.get(key) for key in ('id', 'clientOrderId', 'status', 'symbol', 'side', 'amount', 'filled', 'average', 'cost')}
    runtime.store.set_setting('order.'+job['id'],receipt)
    return receipt


def budget_order(runtime, job):
    """Scheduled, quote-budgeted spot limit buys with persisted reservations."""
    from decimal import Decimal
    data = job['payload']
    if data.get('retry_of'):
        receipt=runtime.store.setting('order.'+data['retry_of'])
        if receipt:
            runtime.store.set_setting('order.'+job['id'],receipt)
            return receipt
    identifier = data['strategy_id']
    state_key = 'budget.' + identifier
    state = runtime.store.setting(state_key)
    if state is None:
        total = Decimal(str(data['budget']))
        if not total.is_finite() or total <= 0:
            raise ValueError('Toplam bütçe pozitif olmalı')
        state = {'remaining': str(total), 'pending': [], 'orders': []}
    if state.get('pending'):
        raise ValueError('Son emrin sonucu kontrol edilmeli. Borsa emir geçmişini incele. Otomatik tekrar durduruldu.')
    remaining = Decimal(state['remaining'])
    per_order = Decimal(str(data['per_order']))
    if not per_order.is_finite() or per_order <= 0:
        raise ValueError('Emir başına tutar pozitif olmalı')
    amount_to_spend = min(remaining, per_order)
    if amount_to_spend <= 0:
        return {'exhausted':True,'remaining':str(remaining)}
    import hashlib
    expected = data.get('account_fingerprint')
    actual = hashlib.sha256(runtime.keys.get('exchange_key', '').encode()).hexdigest()
    if expected and actual != expected:
        raise ValueError('Planın oluşturulduğu API hesabının anahtarını yeniden bağla')
    client = exchange(runtime, data.get('exchange_config'))
    client.load_markets()
    symbol = data['symbol']
    if not client.market(symbol).get('spot'):
        raise ValueError('Yalnızca spot piyasalar desteklenir')
    ticker = client.fetch_ticker(symbol)
    price = Decimal(str(ticker.get('ask') or ticker['last']))
    ceiling = Decimal(str(data.get('max_price') or price))
    if price > ceiling:
        return {'skipped':True,'reason':'Fiyat üst sınırın üzerinde','price':str(price)}
    limit = Decimal(client.price_to_precision(symbol, float(price)))
    quantity = Decimal(client.amount_to_precision(symbol, float(amount_to_spend/limit)))
    cost = limit * quantity
    if quantity <= 0 or cost > amount_to_spend:
        raise ValueError('Bütçe borsanın miktar hassasiyetine yeterli değil')
    action = {'symbol':symbol,'price':str(limit),'quantity':str(quantity),'quote_cost':str(cost),'remaining_budget':str(remaining),'sandbox':data.get('exchange_config',runtime.store.setting('exchange',{})).get('sandbox',True)}
    if not runtime.permission(job['id'], 'budget_order', action):
        return {'denied':True}
    reservation = {'job_id':job['id'],'quote_cost':str(cost)}
    state['remaining'] = str(remaining-cost)
    state['pending'] = [reservation]
    runtime.store.set_setting(state_key, state)
    params = {'newClientOrderId':'workspace'+job['id'][:24]} if client.id == 'binance' else {}
    result = client.create_order(symbol, 'limit', 'buy', float(quantity), float(limit), params)
    state['pending'] = []
    state['orders'].append({'id':result.get('id'),'symbol':symbol,'cost_reserved':str(cost),'status':result.get('status')})
    runtime.store.set_setting(state_key,state)
    receipt={'order_id':result.get('id'),'remaining':state['remaining'],'reserved_cost':str(cost),'status':result.get('status')}
    runtime.store.set_setting('order.'+job['id'],receipt)
    return receipt
