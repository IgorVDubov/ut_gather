"""
Signal handler для определения состояния оборудования по бегущему среднему.

Здесь находится только signal-specific часть алгоритма.
Подтверждение состояний, timeout-ы и запись истории выполняются
общим state_processor.process_equipment_state().
"""

from dataconnector import db_put_state

from .state_processor import STATE_OFF, STATE_STAND, STATE_WORK, process_equipment_state


def _update_running_average_5(vars) -> None:
    """
    Обновляет бегущее среднее из пяти последних достоверных значений.

    При первом достоверном измерении всё окно заполняется одним значением,
    чтобы начальные нули не создавали ложный OFF/STAND.
    """
    value = vars.result_in

    if vars.signal_init:
        vars.v1 = value
        vars.v2 = value
        vars.v3 = value
        vars.v4 = value
        vars.v5 = value
        vars.signal_init = False

    else:
        vars.v5 = vars.v4
        vars.v4 = vars.v3
        vars.v3 = vars.v2
        vars.v2 = vars.v1
        vars.v1 = value

    vars.result = (vars.v1 + vars.v2 + vars.v3 + vars.v4 + vars.v5) / 5


def _update_running_average_5_v2(vars) -> None:
    """
    Обновляет бегущее среднее из пяти последних достоверных значений.

    При первом достоверном измерении всё окно заполняется одним значением,
    чтобы начальные нули не создавали ложный OFF/STAND.
    """
    value = vars.signal_2_in

    if vars.signal_2_init:
        vars.v2_1 = value
        vars.v2_2 = value
        vars.v2_3 = value
        vars.v2_4 = value
        vars.v2_5 = value
        vars.signal_2_init = False

    else:
        vars.v2_5 = vars.v2_4
        vars.v2_4 = vars.v2_3
        vars.v2_3 = vars.v2_2
        vars.v2_2 = vars.v2_1
        vars.v2_1 = value

    vars.signal_2 = (vars.v2_1 + vars.v2_2 + vars.v2_3 + vars.v2_4 + vars.v2_5) / 5


def _update_running_average_10(vars) -> None:
    """
    Обновляет бегущее среднее из 10 последних достоверных значений.

    При первом достоверном измерении всё окно заполняется одним значением,
    чтобы начальные нули не создавали ложный OFF/STAND.
    """
    value = vars.result_in

    if vars.signal_init:
        vars.v1 = value
        vars.v2 = value
        vars.v3 = value
        vars.v4 = value
        vars.v5 = value
        vars.v6 = value
        vars.v7 = value
        vars.v8 = value
        vars.v9 = value
        vars.v10 = value
        vars.signal_init = False

    else:
        vars.v10 = vars.v9
        vars.v9 = vars.v8
        vars.v8 = vars.v7
        vars.v7 = vars.v6
        vars.v6 = vars.v5
        vars.v5 = vars.v4
        vars.v4 = vars.v3
        vars.v3 = vars.v2
        vars.v2 = vars.v1
        vars.v1 = value

    vars.result = (
        vars.v1
        + vars.v2
        + vars.v3
        + vars.v4
        + vars.v5
        + vars.v6
        + vars.v7
        + vars.v8
        + vars.v9
        + vars.v10
    ) / 10


def _calc_2bit_state(state: int):
    return int(f"{state:02b}"[1]), int(f"{state:02b}"[0])


def AI_level(vars):
    """
    Определяет OFF/STAND/WORK по бегущему среднему из пяти значений.

    Назначение:
        Преобразовать входной аналоговый сигнал в `detected_state` и передать
        его общему `process_equipment_state()`.

    Контракты:
        - Этот handler не реализует min_length, tech_timeout, work_timeout,
          dost_timeout и db_write_counter.
        - Этот handler не формирует STATE_NA самостоятельно.
        - При недостоверном входе detected_state=None, signal_valid=False.
    """
    # Args для канала r_level.
    #
    # Signal-specific:
    # "result_in": "self.result_in",
    # "result": "self.result",
    # "dost": "self.dost",
    # "gr_stand": 1,
    # "gr_work": 8,
    # "signal_init": True,
    # "v1": 0,
    # "v2": 0,
    # "v3": 0,
    # "v4": 0,
    # "v5": 0,
    #
    # Common state_processor:
    # "min_length": settings.MIN_STORED_IDLE_LENGTH,
    # "tech_timeout": "...",
    # "work_timeout": "...",
    # "dost_timeout": "...",
    # "state": 0,
    # "state_init": True,
    # "current_state": None,
    # "current_state_time": None,
    # "candidate_state": None,
    # "candidate_time": None,
    # "candidate_timer_time": None,
    # "saved_state": None,
    # "saved_time": None,
    # "saved_length": 0,
    # "dost_lost_time": None,
    # "db_write_counter": "db_writer.args.db_write_counter",
    # "db_write_counter_last": 0,
    # "stop_signal": False,
    # "db_queue": "databus.db_interface",
    # "m_id": ...,
    # "project_id": ...,
    #

    signal_valid = bool(vars.dost) and vars.result_in is not None

    detected_state = None

    if signal_valid:
        _update_running_average_5(vars)

        if vars.result <= vars.gr_stand:
            detected_state = STATE_OFF

        elif vars.result < vars.gr_work:
            detected_state = STATE_STAND

        else:
            detected_state = STATE_WORK

    state = process_equipment_state(
        vars,
        detected_state=detected_state,
        signal_valid=signal_valid,
        db_put_state=db_put_state,
    )
    # легаси биты состояния для совместимости с utserver v1
    if hasattr(vars, "state_ch_b1") and hasattr(vars, "state_ch_b2"):
        vars.state_ch_b1, vars.state_ch_b2 = _calc_2bit_state(state)


def AIxAI_level(vars):
    """
    Определяет OFF/STAND/WORK по бегущему среднему из пяти значений по
    2-м аналоговым сигналам. Переход в РАБОТУ по алгоритму

    Назначение:
        Преобразовать входной аналоговый сигнал в `detected_state` и передать
        его общему `process_equipment_state()`.

    Контракты:
        - Этот handler не реализует min_length, tech_timeout, work_timeout,
          dost_timeout и db_write_counter.
        - Этот handler не формирует STATE_NA самостоятельно.
        - При недостоверном входе detected_state=None, signal_valid=False.
    """
    # Args для канала r_level.
    #
    # Signal-specific:
    # "result_in": "self.result_in",
    # "result": "self.result",
    # "dost": "self.dost",
    # "gr_stand": 1,
    # "gr_work": 8,
    # "signal_init": True,
    # "v1": 0,
    # "v2": 0,
    # "v3": 0,
    # "v4": 0,
    # "v5": 0,
    #
    # Common state_processor:
    # "min_length": settings.MIN_STORED_IDLE_LENGTH,
    # "tech_timeout": "...",
    # "work_timeout": "...",
    # "dost_timeout": "...",
    # "state": 0,
    # "state_init": True,
    # "current_state": None,
    # "current_state_time": None,
    # "candidate_state": None,
    # "candidate_time": None,
    # "candidate_timer_time": None,
    # "saved_state": None,
    # "saved_time": None,
    # "saved_length": 0,
    # "dost_lost_time": None,
    # "db_write_counter": "db_writer.args.db_write_counter",
    # "db_write_counter_last": 0,
    # "stop_signal": False,
    # "db_queue": "databus.db_interface",
    # "m_id": ...,
    # "project_id": ...,
    #

    signal_valid = bool(vars.dost) and vars.result_in is not None

    detected_state = None

    if signal_valid:
        _update_running_average_10(vars)
        _update_running_average_5_v2(vars)
        s1 = vars.k1 * vars.result
        s2 = vars.k2 * vars.signal_2
        if s1 > 0 or s2 > 0:
            dzero = 0.1
        else:
            dzero = 0
        result = dzero + (s1 * s2)

        if result <= vars.gr_stand:
            detected_state = STATE_OFF

        elif result < vars.gr_work:
            detected_state = STATE_STAND
        else:
            detected_state = STATE_WORK

    state = process_equipment_state(
        vars,
        detected_state=detected_state,
        signal_valid=signal_valid,
        db_put_state=db_put_state,
    )
    # легаси биты состояния для совместимости с utserver v1
    if hasattr(vars, "state_ch_b1") and hasattr(vars, "state_ch_b2"):
        vars.state_ch_b1, vars.state_ch_b2 = _calc_2bit_state(state)


def AIx2_signal_state(vars):
    signal_valid = (
        vars.dost_1
        and vars.dost_2
        and vars.signal_1 is not None
        and vars.signal_2 is not None
    )
    """
    Определяет OFF/STAND/WORK по 2 сигналам, где уровень одного отвечает за 
    простой/откл, уровень второго за признак работы.

    """

    detected_state = None

    if signal_valid:
        OFF_state = not (vars.signal_1 > vars.gr_stand)
        WORK_state = vars.signal_2 > vars.gr_work
        detected_state = OFF_state + (not OFF_state) * (2 + WORK_state)

    state = process_equipment_state(
        vars,
        detected_state=detected_state,
        signal_valid=signal_valid,
        db_put_state=db_put_state,
    )
    # легаси биты состояния для совместимости с utserver v1
    if hasattr(vars, "state_ch_b1") and hasattr(vars, "state_ch_b2"):
        vars.state_ch_b1, vars.state_ch_b2 = _calc_2bit_state(state)


def _di_value(value):
    if isinstance(value, (list, tuple)):
        return value[0] if value else None
    return value


def DIx2_signal_state(vars):
    """DI1: power, DI2: work. Each input may be scalar or a list."""
    power = _di_value(vars.signal_1)
    work = _di_value(vars.signal_2)
    signal_valid = bool(vars.dost_1 and vars.dost_2) and power in (0, 1) and work in (0, 1)
    detected_state = None
    if signal_valid:
        if not power:
            detected_state = STATE_OFF
        else:
            detected_state = STATE_WORK if work else STATE_STAND

    state = process_equipment_state(
        vars,
        detected_state=detected_state,
        signal_valid=signal_valid,
        db_put_state=db_put_state,
    )
    # легаси биты состояния для совместимости с utserver v1
    if hasattr(vars, "state_ch_b1") and hasattr(vars, "state_ch_b2"):
        vars.state_ch_b1, vars.state_ch_b2 = _calc_2bit_state(state)


def state_data_signal(vars):
    """Принимает готовый код состояния 1, 2 или 3."""
    signal_valid = bool(vars.dost) and vars.result_in is not None
    detected_state = vars.result_in if signal_valid else None
    state = process_equipment_state(
        vars,
        detected_state=detected_state,
        signal_valid=signal_valid,
        db_put_state=db_put_state,
    )
    # легаси биты состояния для совместимости с utserver v1
    if hasattr(vars, "state_ch_b1") and hasattr(vars, "state_ch_b2"):
        vars.state_ch_b1, vars.state_ch_b2 = _calc_2bit_state(state)


def state_data_di(vars):
    """Single DI: 0 = OFF, 1 = WORK. Invalid input means N/A."""
    value = vars.result_in
    if isinstance(value, (list, tuple)):
        value = value[0] if len(value) == 1 else None
    signal_valid = bool(vars.dost) and value in (0, 1)
    detected_state = None
    if signal_valid:
        detected_state = STATE_WORK if value else STATE_OFF
    state = process_equipment_state(
        vars,
        detected_state=detected_state,
        signal_valid=signal_valid,
        db_put_state=db_put_state,
    )
    if hasattr(vars, "state_ch_b1") and hasattr(vars, "state_ch_b2"):
        vars.state_ch_b1, vars.state_ch_b2 = _calc_2bit_state(state)


def state_data_di_list(vars):
    """DI[0] — питание, DI[1] — работа. Без питания состояние всегда OFF."""
    inputs = vars.result_in
    signal_valid = (
        bool(vars.dost)
        and isinstance(inputs, (list, tuple))
        and len(inputs) >= 2
        and None not in inputs[:2]
    )
    detected_state = None
    if signal_valid:
        if not inputs[0]:
            detected_state = STATE_OFF
        else:
            detected_state = STATE_WORK if inputs[1] else STATE_STAND
    state = process_equipment_state(
        vars,
        detected_state=detected_state,
        signal_valid=signal_valid,
        db_put_state=db_put_state,
    )
    # легаси биты состояния для совместимости с utserver v1
    if hasattr(vars, "state_ch_b1") and hasattr(vars, "state_ch_b2"):
        vars.state_ch_b1, vars.state_ch_b2 = _calc_2bit_state(state)
