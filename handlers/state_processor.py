from datetime import datetime, timedelta
from typing import Callable

STATE_NA = 0
STATE_OFF = 1
STATE_STAND = 2
STATE_WORK = 3

DETECTED_STATES = {
    STATE_OFF,
    STATE_STAND,
    STATE_WORK,
}


def _process_counters(vars, now: datetime, db_put_state: Callable) -> None:
    """Independent counter schedule. Example bindings for channel 2040:

    "counters_data": ["2041.result", "2042.result_in"],
    "counters_ids": [2041, 2042],
    "counters_reset": ["2044.result_in"],
    "db_write_counters_counter": "counters_write_scheduller.args.write_counter",
    "db_write_counters_counter_last": 0,
    """
    # During startup with invalid input, only the first poll has no loss timestamp.
    if vars.state_init and vars.dost_lost_time is None:
        if not vars.counters_data or len(vars.counters_data) != len(vars.counters_ids):
            raise ValueError(
                "counters_data and counters_ids must have equal nonzero lengths"
            )
        if not vars.counters_reset:
            raise ValueError("counters_reset requires at least one reset binding")
        vars.db_write_counters_counter_last = vars.db_write_counters_counter

    trigger = vars.db_write_counters_counter
    if not vars.stop_signal and trigger == vars.db_write_counters_counter_last:
        return

    # Software counters clear to False, Modbus write_once clears to None.
    if any(vars.counters_reset):
        return

    values = tuple(vars.counters_data)
    if None in values:
        # Retry the whole group before resetting a shared register.
        return

    commands = []
    for counter_id, value in zip(vars.counters_ids, values):
        command = db_put_state(
            vars.db_queue,
            {
                "id": counter_id,
                "project_id": vars.project_id,
                "db_idx": vars.db_idx,
                "time": now,
                "state": 7,
                "length": value,
            },
        )

        commands.append(command)

    vars.db_write_counters_counter_last = trigger
    if vars.stop_signal:
        # A shared output must never clear a partially saved group.
        if not commands or any(command is None for command in commands):
            return
        remaining = len(commands)

        def confirmed():
            nonlocal remaining
            remaining -= 1
            if remaining == 0:
                for i in range(len(vars.counters_reset)):
                    vars.counters_reset[i] = True

        for command in commands:
            command.on_success = confirmed
        return

    for i in range(len(vars.counters_reset)):
        vars.counters_reset[i] = True


def process_equipment_state(
    vars,
    detected_state: int | None,
    signal_valid: bool,
    *,
    db_put_state: Callable,
    time_now: datetime | None = None,
) -> int:
    """
    Общий state processor оборудования.

    Назначение:
        Принимает уже рассчитанное состояние оборудования и выполняет общий
        для всех signal-handler-ов механизм:
        - фильтрацию коротких состояний;
        - tech_timeout при выходе из WORK;
        - work_timeout при входе в WORK;
        - dost_timeout и переход в NA;
        - нормализацию последовательности состояний;
        - принудительный разрыв по db_write_counter;
        - запись законченных отрезков в БД.

    Входы:
        detected_state:
            Результат конкретного signal-handler-а:
                STATE_OFF / STATE_STAND / STATE_WORK.
            При signal_valid=False должен передаваться None.

        signal_valid:
            True, если исходные сигналы достоверны и detected_state можно
            использовать.
            False означает потерю достоверности; переход в NA выполняется
            только после dost_timeout.

        db_put_state:
            Функция с контрактом:
                db_put_state(db_queue, payload)

        time_now:
            Время текущего вызова. Если None, используется datetime.now().
            Отдельный аргумент нужен для детерминированных тестов.

    Side effects:
        Изменяет runtime args в vars и ставит законченные state-сегменты
        в очередь БД через db_put_state().

    Контракты:
        - В штатном режиме два одинаковых соседних состояния в БД не создаются.
        - Исключение: db_write_counter задаёт hard boundary смены/дня и может
          создать два одинаковых состояния по разные стороны границы.
        - Короткое неподтверждённое состояние не создаёт DB-сегмент.
        - tech_timeout применяется только к выходу из WORK.
        - work_timeout применяется только к входу в WORK.
        - dost_timeout применяется только к потере достоверности.
    """
    now = time_now or datetime.now()

    if signal_valid and detected_state not in DETECTED_STATES:
        raise ValueError(
            f"detected_state must be one of {sorted(DETECTED_STATES)} "
            f"when signal_valid=True, got {detected_state!r}"
        )

    if hasattr(vars, "counters_data"):
        _process_counters(vars, now, db_put_state)

    # На старте синхронизируем локальный counter с общим.
    # Сам запуск канала не является командой принудительной записи.
    if vars.state_init:
        vars.db_write_counter_last = vars.db_write_counter

    force_db_write = (
        not vars.state_init and vars.db_write_counter != vars.db_write_counter_last
    )

    # ------------------------------------------------------------------
    # Потеря достоверности
    # ------------------------------------------------------------------

    if not signal_valid:
        if vars.dost_lost_time is None:
            vars.dost_lost_time = now

        lost_start = vars.dost_lost_time
        dost_timeout = _timeout_value(vars, "dost_timeout")
        na_boundary = lost_start + timedelta(seconds=dost_timeout)

        # До dost_timeout оставляем последнее подтверждённое состояние.
        if now >= na_boundary:
            _clear_candidate(vars)

            if vars.state_init:
                vars.current_state = STATE_NA
                vars.current_state_time = na_boundary
                vars.state_init = False

            elif vars.current_state != STATE_NA:
                _switch_confirmed_state(
                    vars,
                    new_state=STATE_NA,
                    boundary=na_boundary,
                    db_put_state=db_put_state,
                )

        if force_db_write:
            _force_split(
                vars,
                boundary=now,
                db_put_state=db_put_state,
            )
            vars.db_write_counter_last = vars.db_write_counter

        if vars.stop_signal:
            _stop_flush(
                vars,
                boundary=now,
                db_put_state=db_put_state,
            )

        vars.state = STATE_NA if vars.current_state is None else vars.current_state
        return vars.state

    # ------------------------------------------------------------------
    # Достоверность восстановилась
    # ------------------------------------------------------------------

    if vars.dost_lost_time is not None:
        lost_start = vars.dost_lost_time
        lost_duration = _seconds(lost_start, now)
        dost_timeout = _timeout_value(vars, "dost_timeout")

        # Если между вызовами успел закончиться dost_timeout,
        # сначала формируем NA, затем обрабатываем восстановившийся сигнал.
        if lost_duration >= dost_timeout:
            na_boundary = lost_start + timedelta(seconds=dost_timeout)

            _clear_candidate(vars)

            if vars.state_init:
                vars.current_state = STATE_NA
                vars.current_state_time = na_boundary
                vars.state_init = False

            elif vars.current_state != STATE_NA:
                _switch_confirmed_state(
                    vars,
                    new_state=STATE_NA,
                    boundary=na_boundary,
                    db_put_state=db_put_state,
                )

        # Короткая потеря достоверности не должна продвигать timeout
        # неподтверждённого candidate-state.
        elif vars.candidate_timer_time is not None:
            vars.candidate_timer_time += timedelta(seconds=lost_duration)

        vars.dost_lost_time = None

    # ------------------------------------------------------------------
    # Первый достоверный state
    # ------------------------------------------------------------------

    if vars.state_init:
        vars.current_state = detected_state
        vars.current_state_time = now
        vars.state_init = False
        _clear_candidate(vars)

    # ------------------------------------------------------------------
    # Обычная state-machine
    # ------------------------------------------------------------------

    else:
        _process_detected_state(
            vars,
            detected_state=detected_state,
            time_now=now,
            db_put_state=db_put_state,
        )

    # ------------------------------------------------------------------
    # Hard boundary смены / дня
    # ------------------------------------------------------------------

    if force_db_write:
        _force_split(
            vars,
            boundary=now,
            db_put_state=db_put_state,
        )
        vars.db_write_counter_last = vars.db_write_counter

    # ------------------------------------------------------------------
    # Остановка ядра
    # ------------------------------------------------------------------

    if vars.stop_signal:
        _stop_flush(
            vars,
            boundary=now,
            db_put_state=db_put_state,
        )

    vars.state = vars.current_state
    return vars.state


def _process_detected_state(
    vars,
    detected_state: int,
    time_now: datetime,
    db_put_state: Callable,
) -> None:
    """
    Обрабатывает очередной достоверный OFF/STAND/WORK.

    `current_state` — подтверждённое состояние.
    `candidate_state` — новое состояние, которое ещё проходит временной фильтр.
    """

    # --------------------------------------------------------------
    # Нового candidate пока нет
    # --------------------------------------------------------------

    if vars.candidate_state is None:
        if detected_state != vars.current_state:
            _start_candidate(
                vars,
                state=detected_state,
                time_now=time_now,
            )
        return

    candidate_state = vars.candidate_state

    candidate_elapsed = _seconds(
        vars.candidate_timer_time,
        time_now,
    )

    candidate_timeout = _candidate_timeout(
        vars,
        from_state=vars.current_state,
        to_state=candidate_state,
    )

    # --------------------------------------------------------------
    # Candidate продолжается
    # --------------------------------------------------------------

    if detected_state == candidate_state:
        if candidate_elapsed >= candidate_timeout:
            _confirm_candidate(
                vars,
                db_put_state=db_put_state,
            )
        return

    # --------------------------------------------------------------
    # Candidate уже успел стать полноценным до новой смены сигнала
    # --------------------------------------------------------------

    if candidate_elapsed >= candidate_timeout:
        _confirm_candidate(
            vars,
            db_put_state=db_put_state,
        )

        # После подтверждения предыдущего candidate текущий raw-state
        # рассматриваем как новое событие.
        _process_detected_state(
            vars,
            detected_state=detected_state,
            time_now=time_now,
            db_put_state=db_put_state,
        )
        return

    # --------------------------------------------------------------
    # Вернулись в подтверждённое состояние до timeout
    #
    # WORK  -> STAND(short) -> WORK
    # STAND -> WORK(short)  -> STAND
    # OFF   -> WORK(short)  -> OFF
    #
    # Candidate полностью исчезает из истории.
    # --------------------------------------------------------------

    if detected_state == vars.current_state:
        _clear_candidate(vars)
        return

    # --------------------------------------------------------------
    # Специальный случай выхода из WORK:
    #
    # WORK -> STAND -> OFF
    # WORK -> OFF   -> STAND
    #
    # Смена одного non-WORK candidate другим означает, что это уже
    # не технологический останов.
    #
    # WORK заканчивается в момент первого выхода из него.
    # Первый non-WORK становится текущим состоянием, а второй начинает
    # собственный min_length buffer.
    # --------------------------------------------------------------

    if (
        vars.current_state == STATE_WORK
        and candidate_state in (STATE_STAND, STATE_OFF)
        and detected_state in (STATE_STAND, STATE_OFF)
        and detected_state != candidate_state
    ):
        _accept_completed_segment(
            vars,
            state=STATE_WORK,
            start=vars.current_state_time,
            end=vars.candidate_time,
            db_put_state=db_put_state,
        )

        # Если первый non-WORK уже прожил min_length, он является
        # полноценным разделителем состояний. WORK можно окончательно
        # отправить в БД, не дожидаясь дальнейшей судьбы второго candidate.
        if candidate_elapsed >= _min_length(vars) and vars.saved_state == STATE_WORK:
            _flush_saved_segment(
                vars,
                db_put_state=db_put_state,
            )

        vars.current_state = candidate_state
        vars.current_state_time = vars.candidate_time

        _clear_candidate(vars)

        _start_candidate(
            vars,
            state=detected_state,
            time_now=time_now,
        )
        return

    # --------------------------------------------------------------
    # Любой другой third-state.
    #
    # Например:
    # STAND -> WORK(short) -> OFF
    #
    # Короткий WORK не существует в истории; STAND продолжается,
    # OFF начинает новый candidate.
    # --------------------------------------------------------------

    _clear_candidate(vars)

    _start_candidate(
        vars,
        state=detected_state,
        time_now=time_now,
    )


def _candidate_timeout(
    vars,
    from_state: int,
    to_state: int,
) -> float:
    """
    Возвращает минимальное время подтверждения candidate-state.

    Все состояния проходят min_length.

    Дополнительно:
        WORK -> STAND/OFF:
            max(min_length, tech_timeout)

        STAND/OFF/NA -> WORK:
            max(min_length, work_timeout)

        STAND <-> OFF:
            min_length
    """
    timeout = _min_length(vars)

    if from_state == STATE_WORK and to_state in (STATE_STAND, STATE_OFF):
        timeout = max(
            timeout,
            _timeout_value(vars, "tech_timeout"),
        )

    elif from_state != STATE_WORK and to_state == STATE_WORK:
        timeout = max(
            timeout,
            _timeout_value(vars, "work_timeout"),
        )

    return timeout


def _confirm_candidate(
    vars,
    db_put_state: Callable,
) -> None:
    """
    Подтверждает candidate-state.

    Фактическая граница состояния — `candidate_time`, то есть момент
    первого обнаружения нового состояния, а не момент окончания timeout.
    """
    new_state = vars.candidate_state
    boundary = vars.candidate_time

    _switch_confirmed_state(
        vars,
        new_state=new_state,
        boundary=boundary,
        db_put_state=db_put_state,
    )

    _clear_candidate(vars)


def _switch_confirmed_state(
    vars,
    new_state: int,
    boundary: datetime,
    db_put_state: Callable,
) -> None:
    """
    Завершает current_state и переводит processor в new_state.

    `saved_*` используется как последний законченный, но ещё не обязательно
    записанный нормализованный сегмент.

    Если после удаления коротких состояний новый state совпадает с saved_state,
    сегмент открывается снова с saved_time вместо создания двух одинаковых
    соседних записей.
    """
    old_state = vars.current_state
    old_start = vars.current_state_time

    if old_state is not None and old_start is not None:
        _accept_completed_segment(
            vars,
            state=old_state,
            start=old_start,
            end=boundary,
            db_put_state=db_put_state,
        )

    # Между saved_state и новым state не осталось полноценного другого
    # состояния: это один логический непрерывный сегмент.
    if vars.saved_state == new_state:
        merged_start = vars.saved_time

        _clear_saved(vars)

        vars.current_state = new_state
        vars.current_state_time = merged_start
        return

    # Новый подтверждённый state гарантирует, что предыдущий saved
    # уже отделён полноценным состоянием и может быть записан.
    if vars.saved_state is not None:
        _flush_saved_segment(
            vars,
            db_put_state=db_put_state,
        )

    vars.current_state = new_state
    vars.current_state_time = boundary


def _accept_completed_segment(
    vars,
    state: int,
    start: datetime,
    end: datetime,
    db_put_state: Callable,
    *,
    force: bool = False,
) -> bool:
    """
    Передаёт законченный сегмент в нормализующий DB-buffer.

    Правила:
        - WORK/STAND/OFF короче min_length отбрасываются;
        - NA уже отфильтрован dost_timeout и считается полноценным состоянием;
        - одинаковые соседние saved-сегменты объединяются;
        - force=True используется только для hard boundary смены/дня/stop.
    """
    if state is None or start is None or end is None or end <= start:
        return False

    length = _seconds(start, end)

    if not force and state != STATE_NA and length < _min_length(vars):
        return False

    if vars.saved_state is None:
        vars.saved_state = state
        vars.saved_time = start
        vars.saved_length = length
        return True

    # Одинаковые логические сегменты объединяем.
    #
    # Это позволяет:
    # STAND -> OFF(short) -> STAND
    # превратить в один STAND.
    if vars.saved_state == state:
        vars.saved_length = _seconds(
            vars.saved_time,
            end,
        )
        return True

    # Появился другой полноценный сегмент:
    # предыдущий saved уже можно писать.
    _flush_saved_segment(
        vars,
        db_put_state=db_put_state,
    )

    vars.saved_state = state
    vars.saved_time = start
    vars.saved_length = length

    return True


def _flush_saved_segment(
    vars,
    db_put_state: Callable,
) -> bool:
    """
    Записывает saved-сегмент в DB queue и очищает saved-buffer.
    """
    if vars.saved_state is None or vars.saved_time is None or vars.saved_length <= 0:
        _clear_saved(vars)
        return False

    payload = {
        "id": vars.m_id,
        "project_id": vars.project_id,
        "db_idx": vars.db_idx,
        "time": vars.saved_time.strftime("%Y-%m-%d %H:%M:%S"),
        "state": vars.saved_state,
        "length": int(round(vars.saved_length)),
    }

    # Контракт совместим с существующим dc.db_put_state(db_queue, payload).
    db_put_state(
        vars.db_queue,
        payload,
    )

    _clear_saved(vars)
    return True


def _force_split(
    vars,
    boundary: datetime,
    db_put_state: Callable,
) -> None:
    """
    Создаёт hard boundary на границе смены/дня.

    Это единственный штатный случай, когда в БД разрешены два одинаковых
    state подряд: первый относится к закончившейся смене, второй продолжает
    то же физическое состояние в следующей.

    Если в момент boundary существует неподтверждённый candidate, поведение
    соответствует старому write_init:
        - до boundary сохраняется подтверждённое current_state;
        - после boundary candidate становится текущим состоянием.
    """
    if vars.current_state is None or vars.current_state_time is None:
        _clear_candidate(vars)
        return

    if vars.candidate_state is not None:
        next_state = vars.candidate_state

        _accept_completed_segment(
            vars,
            state=vars.current_state,
            start=vars.current_state_time,
            end=boundary,
            db_put_state=db_put_state,
            force=True,
        )

        _flush_saved_segment(
            vars,
            db_put_state=db_put_state,
        )

        vars.current_state = next_state
        vars.current_state_time = boundary

        _clear_candidate(vars)
        return

    _accept_completed_segment(
        vars,
        state=vars.current_state,
        start=vars.current_state_time,
        end=boundary,
        db_put_state=db_put_state,
        force=True,
    )

    _flush_saved_segment(
        vars,
        db_put_state=db_put_state,
    )

    # Физическое состояние не изменилось.
    vars.current_state_time = boundary


def _stop_flush(
    vars,
    boundary: datetime,
    db_put_state: Callable,
) -> None:
    """
    Финально сохраняет текущий сегмент при остановке runtime.

    Неподтверждённый candidate не создаёт отдельный state и относится
    к последнему подтверждённому состоянию.
    """
    if vars.current_state is None or vars.current_state_time is None:
        return

    _clear_candidate(vars)

    _accept_completed_segment(
        vars,
        state=vars.current_state,
        start=vars.current_state_time,
        end=boundary,
        db_put_state=db_put_state,
        force=True,
    )

    _flush_saved_segment(
        vars,
        db_put_state=db_put_state,
    )


def _start_candidate(
    vars,
    state: int,
    time_now: datetime,
) -> None:
    """
    Начинает ожидание подтверждения нового состояния.

    candidate_time:
        фактический момент первого появления состояния.

    candidate_timer_time:
        начало таймера подтверждения.
        Может сдвигаться при краткой потере dost, чтобы время недостоверности
        не засчитывалось в tech_timeout/work_timeout/min_length.
    """
    vars.candidate_state = state
    vars.candidate_time = time_now
    vars.candidate_timer_time = time_now


def _clear_candidate(vars) -> None:
    """Очищает неподтверждённый candidate-state."""
    vars.candidate_state = None
    vars.candidate_time = None
    vars.candidate_timer_time = None


def _clear_saved(vars) -> None:
    """Очищает нормализующий буфер законченного сегмента."""
    vars.saved_state = None
    vars.saved_time = None
    vars.saved_length = 0.0


def _min_length(vars) -> float:
    """Возвращает минимальную сохраняемую длину state-сегмента."""
    return _timeout_value(
        vars,
        "min_length",
    )


def _timeout_value(
    vars,
    name: str,
) -> float:
    """Возвращает неотрицательное timeout-значение из runtime args."""
    value = getattr(
        vars,
        name,
        0,
    )

    if value is None:
        return 0.0

    return max(
        0.0,
        float(value),
    )


def _seconds(
    start: datetime | None,
    end: datetime | None,
) -> float:
    """Возвращает неотрицательную длительность между datetime."""
    if start is None or end is None:
        return 0.0

    return max(
        0.0,
        (end - start).total_seconds(),
    )
