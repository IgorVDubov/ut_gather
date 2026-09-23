"""
Signal handler для определения состояния оборудования по бегущему среднему.

Здесь находится только signal-specific часть алгоритма.
Подтверждение состояний, timeout-ы и запись истории выполняются
общим state_processor.process_equipment_state().
"""

from dataconnector import db_put_state
from state_processor import STATE_OFF, STATE_STAND, STATE_WORK, process_equipment_state


def r_level(vars):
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
    # Больше не нужны:
    # "write_init"
    # "was_write_init"
    # "not_dost_counter"
    # "na_state_before"

    signal_valid = bool(vars.dost) and vars.result_in is not None

    detected_state = None

    if signal_valid:
        _update_running_average(vars)

        if vars.result <= vars.gr_stand:
            detected_state = STATE_OFF

        elif vars.result < vars.gr_work:
            detected_state = STATE_STAND

        else:
            detected_state = STATE_WORK

    process_equipment_state(
        vars,
        detected_state=detected_state,
        signal_valid=signal_valid,
        db_put_state=db_put_state,
    )


def _update_running_average(vars) -> None:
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


def two_signal_state(vars):
    signal_valid = (
        vars.dost_1
        and vars.dost_2
        and vars.signal_1 is not None
        and vars.signal_2 is not None
    )

    detected_state = None

    if signal_valid:
        detected_state = calculate_state_from_two_signals(
            vars.signal_1,
            vars.signal_2,
        )

    process_machine_state(
        vars,
        detected_state=detected_state,
        signal_valid=signal_valid,
    )
