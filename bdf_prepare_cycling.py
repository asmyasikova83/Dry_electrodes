import shutil
import tempfile
import warnings
from pathlib import Path

import mne
import numpy as np
import pyedflib

fname_to_crop = r'C:\Users\msasha\Desktop\dry_electrodes\Эксперимент\session_2\data\day_1\data\S00_rm_last_closed_MCS.bdf'
fname_cycling = r'C:\Users\msasha\Desktop\dry_electrodes\Эксперимент\session_2\data\day_1\data\S00_cycling_MCS.bdf'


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

    f.close()

    return chan, sf


def merge_cropped_with_cycling(
    crop_path_str,
    cycling_path_str,
    out_path_str=None,
    cut_label='Closed',
    cycling_label='Cycling'
):
    crop_path = Path(crop_path_str)
    cycling_path = Path(cycling_path_str)

    out_path = Path(out_path_str)

    # 1. Читаем первый файл и обрезаем по последней метке 'Closed'
    raw_base = mne.io.read_raw_bdf(crop_path, preload=True, verbose=False)
    closed_indices = [
        idx for idx, annot in enumerate(raw_base.annotations)
        if str(annot['description']).strip() == cut_label
    ]

    last_closed_idx = closed_indices[-1]
    last_closed_onset = float(raw_base.annotations[last_closed_idx]['onset'])

    raw_base.annotations.delete(list(range(last_closed_idx, len(raw_base.annotations))))
    raw_base.crop(tmin=0.0, tmax=last_closed_onset, include_tmax=False)
    print(f"Базовый файл обрезан до {last_closed_onset:.3f} с.")

    # 2. Читаем второй файл и вырезаем данные с меткой 'Cycling'
    raw_cyc = mne.io.read_raw_bdf(cycling_path, preload=True, verbose=False)
    cyc_annots = [
        annot for annot in raw_cyc.annotations
        if str(annot['description']).strip() == cycling_label
    ]

    # Берём первую найденную метку 'Cycling' (или можно заменить на [-1], если нужна последняя)
    target_cyc = cyc_annots[0]
    cyc_onset = float(target_cyc['onset'])
    cyc_duration = float(target_cyc['duration'])

    if cyc_duration > 0:
        cyc_tmax = min(cyc_onset + cyc_duration, float(raw_cyc.times[-1]))
        raw_cyc.crop(tmin=cyc_onset, tmax=cyc_tmax, include_tmax=False)
    else:
        # Если duration == 0, берём фрагмент от метки 'Cycling' до конца файла
        raw_cyc.crop(tmin=cyc_onset, tmax=None)

    print(
        f"Из файла {cycling_path.name} вырезан фрагмент '{cycling_label}': "
        f"с {cyc_onset:.3f} с, длительность {raw_cyc.times[-1]:.3f} с."
    )

    # 3. Склеиваем два фрагмента
    raw_combined = mne.concatenate_raws([raw_base, raw_cyc], verbose=False)

    # Пересчитываем аннотации относительно 0.0 с (убираем смещение first_samp)
    # и фильтруем служебные метки склейки MNE ('BAD boundary', 'EDGE boundary')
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

    # 4. Сохраняем результат
    export_bdf(raw_combined, out_path)
    print(f"Объединённый файл успешно сохранён: {out_path}")


if __name__ == '__main__':
    merge_cropped_with_cycling(
        crop_path_str=fname_to_crop,
        cycling_path_str=fname_cycling,
        out_path_str=r'C:\Users\msasha\Desktop\dry_electrodes\Эксперимент\session_2\data\day_1\data\S00_MCS.bdf',
        cut_label='Closed',
        cycling_label='Cycling'
    )
