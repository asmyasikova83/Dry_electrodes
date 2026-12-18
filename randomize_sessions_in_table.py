from functions import randomize_sessions

## Parameters of experiment
n_subjects = 3
# name starts with subject_num ie S03
subject_num = 3
day_num = 2

# Garnitures
#headsets = ['ActiveNew', 'PassiveOld', 'Wet']
headsets = ['MCS', 'ActiveFlex', 'ActiveNanoTubes' ]

# Recording types
recordings_base = ['EyesOpen', 'EyesClosed', 'Bike']

df = randomize_sessions(n_subjects, subject_num, day_num, headsets, recordings_base)

print("First 10 lines of the data table:")
print(df.head(10))