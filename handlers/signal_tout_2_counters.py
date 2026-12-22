from datetime import datetime

import dataconnector as dc
import settings


def signal_tout_2_counters(vars):
    """
    signals values with timeout
    VARS:
        'm_id': 2000                          номкер станка
        'result_in':'5002.resultIn', -              вход от источника
        'dost': 'self.dost',                        достоверность
        'counter_1':'_.result',                     вход от источника счетчика1
        'counters_reset':'_.result_in',             вход от источника записи сигнала сброса счетчика
        'counters_reset_in': '_.result',            вход от источника чтения сигнала сброса счетчика
        'counter_2': _.result_in',                  вход от источника счетчика2
        'counter_1_id': _                           id счетчика2 для записи в БД
        'counter_2_id': _                           id счетчика2 для записи в БД
        'write_init':'прогр_db_writer.args.writeInit',    сигнал принудительной записи
        'write_counters':'прогр_db_writer.args.write_counter_idканала' сигнал записи счетчика
        'state_ch_b1':'11001.args.b1',         бит1 канала статуса
        'state_ch_b2':'11001.args.b2',         бит2 канала статуса
        'dost_timeout':'1001.args.dost_timeout', таймаут достоверности ,с
        'tech_timeout':'1001.args.minLength',   техпростой ,с
        'state':0,                             текущий статус
        'not_dost_counter':0,                   счетчик времени недостоверности
        'init':True,                            флаг инициализации
        'saved_state':0,                       текущий сохраненный отрезок статус
        'saved_length':0,                       текущий сохраненный отрезок длительтность
        'saved_time':0,                         текущий сохраненный отрезок время начала отрезка
        'buffered':False,                       флаг наличия подвешенного отрезок (техпростой или нет)
        'buffer_time':0,                        буферезированный отрезок время начала
        'buffer_state':0,                      буферезированный отрезок сосотяние
        'write_buffer':False,                   флаг для записи подвешенного отрезка при принудительной записи
        'dost_length':0,                        буферезированный отрезок
        'NA_state_before':False,               сохраненный предыдущий статус NA
        'was_write_init':False,                 флаг произошедшей принудительной записи в БД
        'dbQuie':'12001',                       связь с очередью записи в БД
        'cuase':'17002.args.current_cause',          текущая причина простоя
        'cause_time': '17003.args.current_cause_time', текущее время начала простоя
        'idle_handler_name':17002,                канал обработчика простоев
        'project_id': 3,                        id проекта к которому относится канал
        'operator_id': None,                    текущий оператор
        'stop_signal': False,                   сигнал остановки системы
    """
    time_now = datetime.now()
    db_write_flag = False
    dost_change_flag = False
    NA_state = False
    result_in_error = False

    if vars.stop_signal:
        # logger.log('PROG', '!!!!!!!!!!!!!!!!!    get stop signal       !!!!!!!!!!!!!!!!!!!!!!!!!')
        dc.db_put_state(
            vars.db_queue,
            {
                "id": vars.counter_1_id,
                "project_id": vars.project_id,
                "db_idx": vars.db_idx,
                "time": time_now,
                "state": 7,
                "length": vars.counter_1,
            },
        )
        dc.db_put_state(
            vars.db_queue,
            {
                "id": vars.counter_2_id,
                "project_id": vars.project_id,
                "db_idx": vars.db_idx,
                "time": time_now,
                "state": 7,
                "length": vars.counter_2,
            },
        )
        if vars.saved_state is not None:
            dc.db_put_state(
                vars.db_queue,
                {
                    "id": vars.m_id,
                    "project_id": vars.project_id,
                    "db_idx": vars.db_idx,
                    "time": vars.saved_time.strftime("%Y-%m-%d %H:%M:%S"),
                    "state": vars.saved_state,
                    "length": int(
                        round((time_now - vars.saved_time).total_seconds())
                    ),  # 02/08 (was buffer_time)
                },
            )

    if (
        vars.counters_reset is False and vars.counters_reset_in is False
    ):  # если был сигнал отмены сброс_счетчика
        vars.counters_reset = None

    if (
        vars.counters_reset is True and vars.counter_2 == 0
    ):  # если был сигнал отмены сброс_счетчика
        vars.counters_reset = False

    if vars.write_counters:  #           Запись счетчика
        # logger.log('PROG','write_counters')
        vars.write_counters = False
        dc.db_put_state(
            vars.db_queue,
            {
                "id": vars.counter_1_id,
                "project_id": vars.project_id,
                "db_idx": vars.db_idx,
                "time": time_now,
                "state": 7,
                "length": vars.counter_1,
            },
        )
        # TODO здесь пишем  со статусом 7, length - счетчик, time_now
        vars.counters_reset = True  # сбрасываем счетчик в контроллере
        dc.db_put_state(
            vars.db_queue,
            {
                "id": vars.counter_2_id,
                "project_id": vars.project_id,
                "db_idx": vars.db_idx,
                "time": time_now,
                "state": 7,
                "length": vars.counter_2,
            },
        )
        # TODO здесь пишем  со статусом 7, length - счетчик, time_now
        vars.counter_2_reset = True  # сбрасываем счетчик в контроллере
        return

    #           если нет источника или входящий результат пустой массив
    if vars.result_in is None:
        result_in_error = True

    #          вычисление достоверности ждем таймаут, потом выставляется NA_state
    if vars.dost is False or result_in_error:
        vars.not_dost_counter += 1
        if vars.not_dost_counter > vars.dost_timeout:
            NA_state = True
            vars.not_dost_counter = vars.dost_timeout + 1
        else:
            return  # выходим если ждем таймаут
    else:
        vars.not_dost_counter = 0
        NA_state = False

    if vars.NA_state_before != NA_state:
        # logger.log('PROG', f'смена достоверности {NA_state=}')
        dost_change_flag = True
        vars.NA_state_before = NA_state  # запоминаем NA_state
    else:
        dost_change_flag = False

    #           определяем текущий статус
    if not result_in_error:
        state = (not NA_state) * vars.result_in
    else:
        state = 0
    vars.state = state

    #         первоначальная инициализация
    if vars.init:
        # logger.log('PROG', 'vars init')
        vars.init = False
        if result_in_error and not NA_state:
            vars.saved_state = 0
        else:
            vars.saved_state = state
        vars.currentStateTime = time_now
        vars.saved_time = time_now
        vars.saved_length = 0
        vars.buffer_state = state
        vars.buffer_time = time_now
        vars.buffered = False
        vars.write_buffer = False
        vars.was_write_init = False
        vars.state_ch_b1, vars.state_ch_b2 = tuple(
            1 if b == "1" else 0 for b in reversed(bin(state)[2:].zfill(2))
        )

    if state != vars.buffer_state or vars.write_init or dost_change_flag:
        # если меняется интервал или принудительная инициализации записи или недостоверность источника
        # logger.log('PROG', 'меняется интервал или принудительная инициализации записи или недостоверность источника')
        # logger.log('PROG', f'{state=}, {vars.buffer_state=}, {vars.write_init=}, {dost_change_flag=}')
        # logger.log('PROG', 'на входе в условие ')
        # logger.log('PROG', f'saved_state:{vars.saved_state} saved_time:{vars.saved_time.strftime("%Y-%m-%d %H:%M:%S")} saved_length:{vars.saved_length}')
        # logger.log('PROG', f'buffer_state:{vars.buffer_state} buffer_time:{vars.buffer_time.strftime("%Y-%m-%d %H:%M:%S")} ')
        # logger.log('PROG', f'{vars.buffered=} {db_write_flag=} {vars.was_write_init=}')
        # выставляем биты состояния статуса для доступа по модбас для внешних клиентов (совместимость с UTrack SCADA)
        vars.state_ch_b1, vars.state_ch_b2 = tuple(
            1 if b == "1" else 0 for b in reversed(bin(state)[2:].zfill(2))
        )
        print(f"{vars.m_id}:{state=}, {vars.state_ch_b1=}, {vars.state_ch_b2=}")

        if vars.write_init or NA_state or vars.write_buffer:
            # сюда попали тк форсированная запись или статус NA или доп запись буфера
            # logger.log('PROG','если сюда попали тк форсированная запись или статус NA')
            # logger.log('PROG',f'{vars.write_init=} {NA_state=} {vars.write_buffer=}')
            vars.write_init = False
            vars.was_write_init = True
            db_write_flag = True
            if vars.buffered:  # если есть подвешенный отрезок
                # logger.log('PROG',f'есть подвешенный отрезок')
                vars.write_buffer = True
                vars.buffered = False
            else:  # если нет подвешенного отрезка / попадаем сюда если write_buffer
                if (
                    vars.write_buffer
                ):  # если дополнительтно записываем буферный отрезок              27/07
                    # logger.log('PROG',f'пишем буфер')
                    vars.write_buffer = False
                    vars.saved_state = vars.buffer_state
                    vars.saved_time = vars.buffer_time
                    vars.saved_length = (time_now - vars.buffer_time).total_seconds()
                else:  # если нет буф отрезка пишем начало сохраненного отрезка    27/07
                    # logger.log('PROG',f'нет подвешенного отрезка ')
                    vars.saved_length = (time_now - vars.saved_time).total_seconds()
                vars.buffer_state = state
                vars.buffer_time = time_now

        else:  # Если смена статуса
            # logger.log('PROG',f'смена статуса {state=} {vars.buffer_state=}')
            if (time_now - vars.buffer_time).total_seconds() <= vars.tech_timeout:
                # Если техпростой еще не закончился но сменился статус
                # logger.log('PROG','техпростой еще не закончился но сменился статус')
                if state == 3:  # если Работа
                    if vars.saved_state == 3:
                        # logger.log('PROG','state == 3 saved_state == 3')
                        vars.saved_length = (
                            vars.saved_length
                            + (time_now - vars.buffer_time).total_seconds()
                        )
                        vars.buffered = False
                    else:
                        # logger.log('PROG','state = 3 saved_state != 3')
                        vars.saved_length = (
                            time_now - vars.buffer_time
                        ).total_seconds()
                        vars.saved_state = vars.buffer_state
                        vars.saved_time = vars.buffer_time
                        db_write_flag = True
                        vars.buffered = False
                    vars.buffer_state = state
                    vars.buffer_time = time_now
                else:  # Если не Работа
                    # logger.log('PROG','state != 3')
                    if vars.buffer_state == 3:  # в буффере отрезок Работа
                        # logger.log('PROG','в буффере отрезок Работа')
                        if vars.saved_state == 3:  # предыдущий отрезок был Работа
                            # logger.log('PROG','предыдущий отрезок был Работа')
                            vars.saved_length = (
                                vars.saved_length
                                + (time_now - vars.buffer_time).total_seconds()
                            )
                            vars.buffer_state = state
                            vars.buffer_time = time_now
                            vars.buffered = True
                        else:  # предыдущий отрезок был НЕ Работа
                            # logger.log('PROG','предыдущий отрезок был НЕ Работа')
                            vars.saved_length = (
                                time_now - vars.buffer_time
                            ).total_seconds()
                            vars.saved_state = vars.buffer_state
                            vars.saved_time = vars.buffer_time
                            vars.buffer_state = state
                            vars.buffer_time = time_now
                            vars.buffered = True
                    else:  # в буффере отрезок НЕ Работа
                        # logger.log('PROG','в буффере отрезок НЕ Работа')
                        vars.buffer_state = state
                        # buffer_time=time_now; прибавляем время отрезка "неработа" время если меньше таймаута
                        vars.buffered = True
            else:  # техпростой закончился и сменился статус
                # logger.log('PROG','техпростой закончился и сменился статус')
                if vars.saved_state == 3 and vars.buffer_state == 3:  # ------_----
                    # logger.log('PROG','перерыв в работе: vars.saved_state == 3 and vars.buffer_state == 3   ----_----')
                    vars.saved_state = vars.buffer_state
                    vars.saved_length = (
                        vars.saved_length
                        + (time_now - vars.buffer_time).total_seconds()
                    )
                    if vars.was_write_init:  # если предыдущий раз писали по сигналу write_init обновляем saved_time
                        vars.saved_time = vars.buffer_time
                        # logger.log('PROG', f'предыдущий раз писали по сигналу write_init обновляем saved_time {vars.saved_time=}')
                    vars.buffered = True
                else:
                    # logger.log('PROG','не перерыв в работе')
                    vars.saved_state = vars.buffer_state
                    vars.saved_time = vars.buffer_time
                    vars.saved_length = (time_now - vars.buffer_time).total_seconds()
                    if vars.buffer_state == 3:
                        vars.buffered = True
                    else:
                        vars.buffered = False
                        db_write_flag = True
                vars.buffer_state = state
                vars.buffer_time = time_now
                vars.was_write_init = False
        # logger.log('PROG','на выходе из условий ')
        # logger.log('PROG',f'saved_state:{vars.saved_state} saved_time:{vars.saved_time.strftime("%Y-%m-%d %H:%M:%S")} saved_length:{vars.saved_length}')
        # logger.log('PROG',f'buffer_state:{vars.buffer_state} buffer_time:{vars.buffer_time.strftime("%Y-%m-%d %H:%M:%S")} ')
        # logger.log('PROG',f'{vars.buffered=} {db_write_flag=} {vars.was_write_init=}')

    if vars.buffered:
        # если есть отрезок ожидающий записи - пишем его по прошествии tech_timeout
        if (time_now - vars.buffer_time).total_seconds() >= vars.tech_timeout:
            # logger.log('PROG', 'пишем buffered по прошествии tech_timeout')
            db_write_flag = True
            vars.buffered = False

    if db_write_flag:
        # logger.log('PROG',f'db_write: ch:{vars.m_id} t={vars.saved_time.strftime("%Y-%m-%d %H:%M:%S")} s:{vars.saved_state} l:{int(round(vars.saved_length))}' )
        db_write_flag = False
        vars.write_init = False  # сбрасываем флаг инициализации записи если был 1
        if vars.saved_length > settings.MIN_STORED_STATE_LENGTH:
            if vars.saved_state is not None:
                dc.db_put_state(
                    vars.db_queue,
                    {
                        "id": vars.m_id,
                        "project_id": vars.project_id,
                        "db_idx": vars.db_idx,
                        "time": vars.saved_time.strftime("%Y-%m-%d %H:%M:%S"),
                        "state": vars.saved_state,
                        "length": int(round(vars.saved_length)),
                    },
                )
        vars.saved_length = 0  # 02/08
        vars.saved_state = state  # 03/08
        vars.saved_time = time_now  # 03/08
