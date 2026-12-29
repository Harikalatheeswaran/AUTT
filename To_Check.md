Check the following things : 

1. working of the web ui & the sound recognition aroud the play & stop buttons

   **Answer:** It is one button. CSS morphs the green triangle into the red square.

   The ring around it follows the loudness of the sound:

   ```text
   sound (32 ms pieces) -> how loud is it? (RMS) -> decibels -> number from 0 to 1 -> page -> ring grows
   ```

   - `_MeteredSource` in [api.py](src/autt/gui/api.py) measures the latest piece of sound. 0 means -60 dB or
     quieter, 1 means full scale.
   - About 10 times a second Python sends that number to the page. The ring grows by up to 20 % and gets
     brighter (`.record .halo` in [style.css](src/autt/gui/web/style.css)).
   - The ring shows loudness only, so a clap moves it too. A separate voice detector (Silero VAD) decides what
     is speech, and only speech goes to the engine.

2. how the speech was tested without speanking

   **Answer:** Windows' built-in text-to-speech voice (`System.Speech`) wrote sentences straight into WAV files.
   Nothing was played or spoken. Two of them are in [tests/data](tests/data), for example `short_2s.wav`:
   "Please send me the report today."

   [FakeSource](src/autt/sources/fake.py) then feeds a file to AUTT piece by piece, as if it were a microphone.
   The right answer is known, so a test can compare the transcript with it.

   There was also one real microphone test, where you spoke after a beep.

3. how the speaker mic loop back test was done & what it is.

   **Answer:** Loopback means Windows gives AUTT a **copy of the sound on its way to the speaker**. It is like
   plugging a cable into the speaker output. The microphone is not used.

   ```text
   app plays sound -> Windows mixer -+-> speaker -> your ears
                                     +-> loopback copy -> AUTT
   ```

   The test:

   1. Start capturing from the speaker's loopback.
   2. Play `short_2s.wav` through the speakers.
   3. Give the captured copy to Parakeet. It returned exactly "Please send me the report today."

   This is also how AUTT records a video or a call when you pick a speaker in the Input list.

4. how the 1khz sound was produced without the speaker playing it.

   **Answer:** The speaker **did** play it, in an audible test that you approved. You may have missed it: it was
   only three steps of 1 second each, and the first one was very quiet.

   The tone did not come from an audio file. It was calculated, 48,000 numbers per second:

   ```python
   wave = amplitude * np.sin(2 * np.pi * 1000 * t)   # 1000 swings per second = 1 kHz
   ```

   Python sent those numbers to the speaker, and the level meter listened through loopback (question 3).

   The meter's automated tests are silent: they give the same kind of numbers directly to the code, with no
   sound card involved.

5. how the text ascii sound voulume depiction was done, which was crazy

   **Answer:** Turn loudness into a number of characters:

   1. Take a short piece of sound and find its average strength (RMS).
   2. Convert it to decibels, because our ears work roughly that way: `20 * log10(rms)`.
   3. Scale that to the width of the bar and draw it.

   ```python
   filled = max(0, int((level_db + 80) / 80 * 40))  # -80 dB or quieter = 0 characters, 0 dB = 40
   bar = "#" * filled + "." * (40 - filled)
   ```

   Real output from your microphone test:

   ```text
   1.3s rms -119.9 dBFS |........................................|
   1.5s rms  -22.7 dBFS |############################............|
   1.8s rms  -16.1 dBFS |###############################.........|
   ```

   That was a throwaway test script. The polished version is
   [01_Audio_Level_Indicator](01_Audio_Level_Indicator/README.md): it redraws one line 20 times a second, with
   green, yellow and red zones and a `|` that marks the recent peak.

Features : 

1. in the devices input heading : microphones & speakers we can have it in different color, the heading to make it look visually good.

   **Done:** Microphones is cyan and Speakers is amber, in all three themes. Green and red were avoided because
   they already mean Play and Stop.

2. have a clear box in the text region to clear the text, before starting a new recording.

   **Done:** a **Clear** button next to Save audio. It empties the text and keeps the recording. **Undo** is
   shown for 7 seconds.

3. 