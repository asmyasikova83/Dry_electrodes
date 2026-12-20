import shutil
import tempfile
import warnings
from pathlib import Path

import mne
import numpy as np
import pyedflib

fname_source_open = r'C:\Users\msasha\Desktop\dry_electrodes\Эксперимент\session_2\data\day_1\data\S01_MCS.bdf'
fname_target_open = r'C:\Users\msasha\Desktop\dry_electrodes\Эксперимент\session_2\data\day_1\data\S01_MCS_open.bdf'


def export_bdf(raw, fname_bdf):
    target_path = Path(fname_bdf)
    target_path.parent.mkdir(parents=True, exist_ok=True)

    data = raw.get_data()
    sf = float(raw.info["sfreq"])
    chan = list(raw.ch_names)

    with tempfile.NamedTemporaryFile(suffix='.bdf', delete=False) as tmp:
        tmp_path = Path(tmp.name)

    f = None
    try:
        with warnings.catch_warnings():
            warnings.filterwarnings(
                'ignore',
                message=r'.*EDF\+ can only save 8 chars.*',
                category=UserWarning
            )
            f = pyedflib.EdfWriter(str(tmp_path), len(chan), file_type=pyedflib.FILETYPE_BDFPLUS)

            signals_headers = []
            for idx, ch in enumerate(chan):
                sig = data[idx, :]
                phys_min = float(np.min(sig))
                phys_max = float(np.max(sig))

                if np.isclose(phys_min, phys_max):
                    phys_min -= 1e-6
                    phys_max += 1e-6

                signals_headers.append({
                    'label': ch,
                    'dimension': 'V',
                    'sample_frequency': sf,
                    'physical_min': phys_min,
                    'physical_max': phys_max,
                    'digital_min': -8388608,  # 24-bit signed: -2^23
                    'digital_max': 8388607,   # 2^23 - 1
                    'prefilter': '',
                    'transducer': ''
                })

            f.setSignalHeaders(signals_headers)
            f.writeSamples(data)

            for annot in raw.annotations:
                onset_sec = float(annot['onset'])
                duration_sec = float(annot.get('duration', 0))
                description = str(annot['description'])
                f.writeAnnotation(onset_sec, duration_sec, description)

            f.close()
            f = None

        shutil.move(str(tmp_path), str(target_path))

    finally:
        if f is not None:
            try:
                f.close()
            except Exception:
                pass
        if tmp_path.exists():
            try:
                tmp_path.unlink()
            except OSError:
                pass

    return chan, sf


def get_label_intervals(raw, target_label='Open'):
    """Возвращает список кортежей (start_sec, end_sec) для всех меток target_label."""
    sorted_annots = sorted(raw.annotations, key=lambda a: float(a['onset']))
    max_time = float(raw.n_times) / float(raw.info['sfreq'])
    intervals = []

    for idx, annot in enumerate(sorted_annots):
        if str(annot['description']).strip() == target_label:
            start_sec = float(annot['onset'])
            duration_sec = float(annot['duration'])

            if duration_sec > 0:
                end_sec = min(start_sec + duration_sec, max_time)
            else:
                # Если метка точечная (duration == 0), берём интервал до следующей аннотации или до конца файла
                next_onsets = [
                    float(a['onset']) for a in sorted_annots[idx + 1:]
                    if float(a['onset']) > start_sec
                ]
                end_sec = next_onsets[0] if next_onsets else max_time

            if end_sec > start_sec:
                intervals.append((start_sec, end_sec))

    return intervals


def replace_open_at_end(
    source_path_str,
    target_open_path_str,
    out_path_str=None,
    label='Open'
):
    source_path = Path(source_path_str)
    target_path = Path(target_open_path_str)

    if out_path_str is None:
        out_path = source_path.with_name(f"{source_path.stem}_replaced_open{source_path.suffix}")
    else:
        out_path = Path(out_path_str)

    # 1. Загружаем основной файл и вырезаем из него все интервалы 'Open'
    raw_src = mne.io.read_raw_bdf(source_path, preload=True, verbose=False)
    open_intervals_src = get_label_intervals(raw_src, target_label=label)

    if not open_intervals_src:
        print(f"В файле {source_path.name} меток '{label}' не найдено, оставляем запись целиком.")
        segments_to_keep = [raw_src.copy()]
    else:
        print(f"Найдено интервалов '{label}' для удаления в {source_path.name}: {len(open_intervals_src)}")
        # Удаляем сами аннотации 'Open' из исходного объекта
        indices_to_delete = [
            idx for idx, annot in enumerate(raw_src.annotations)
            if str(annot['description']).strip() == label
        ]
        raw_src.annotations.delete(indices_to_delete)

        # Собираем куски сигнала между интервалами 'Open'
        segments_to_keep = []
        current_t = 0.0
        max_src_t = float(raw_src.n_times) / float(raw_src.info['sfreq'])

        for start_sec, end_sec in open_intervals_src:
            if start_sec > current_t:
                seg = raw_src.copy().crop(tmin=current_t, tmax=start_sec, include_tmax=False)
                segments_to_keep.append(seg)
            current_t = max(current_t, end_sec)

        if current_t < max_src_t:
            seg = raw_src.copy().crop(tmin=current_t, tmax=None)
            segments_to_keep.append(seg)

    # 2. Загружаем второй файл и извлекаем из него интервал(ы) 'Open'
    raw_tgt = mne.io.read_raw_bdf(target_path, preload=True, verbose=False)
    open_intervals_tgt = get_label_intervals(raw_tgt, target_label=label)

    if not open_intervals_tgt:
        raise ValueError(f"Метка '{label}' не найдена в файле {target_path.name}")

    open_segments_tgt = []
    for start_sec, end_sec in open_intervals_tgt:
        seg_open = raw_tgt.copy().crop(tmin=start_sec, tmax=end_sec, include_tmax=False)
        open_segments_tgt.append(seg_open)
        print(
            f"Из {target_path.name} извлечён фрагмент '{label}': "
            f"{start_sec:.3f} – {end_sec:.3f} с (длительность {end_sec - start_sec:.3f} с)."
        )

    # Проверка совместимости каналов и частоты дискретизации
    if raw_src.ch_names != raw_tgt.ch_names:
        raise ValueError(f"Не совпадают каналы файлов:\n{raw_src.ch_names}\nvs\n{raw_tgt.ch_names}")
    if not np.isclose(raw_src.info['sfreq'], raw_tgt.info['sfreq']):
        raise ValueError(f"Не совпадает частота дискретизации: {raw_src.info['sfreq']} vs {raw_tgt.info['sfreq']}")

    # 3. Склеиваем очищенную основную запись и новый блок 'Open' в конец
    all_segments = segments_to_keep + open_segments_tgt
    raw_combined = mne.concatenate_raws(all_segments, verbose=False)

    # Очищаем служебные границы склейки MNE и приводим onset к 0.0 с
    first_time = float(raw_combined.first_time)
    clean_onsets = []
    clean_durations = []
    clean_descriptions = []

    for annot in raw_combined.annotations:
        desc = str(annot['description']).strip()
        if desc in ('BAD boundary', 'EDGE boundary'):
            continue
        clean_onsets.append(float(annot['onset']) - first_time)
        clean_durations.append(float(annot['duration']))
        clean_descriptions.append(desc)

    raw_combined.set_annotations(
        mne.Annotations(
            onset=clean_onsets,
            duration=clean_durations,
            description=clean_descriptions
        )
    )

    # 4. Экспортируем итоговый BDF
    export_bdf(raw_combined, out_path)
    print(f"Итоговый файл успешно сохранён: {out_path}")


if __name__ == '__main__':
    replace_open_at_end(
        source_path_str=fname_source_open,
        target_open_path_str=fname_target_open,
        out_path_str=r'C:\Users\msasha\Desktop\dry_electrodes\Эксперимент\session_2\data\day_1\data\S01_MCS_replaced_open.bdf',
        label='Open'
    )
