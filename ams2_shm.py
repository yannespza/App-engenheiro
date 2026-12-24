"""Leitura da memoria compartilhada do Automobilista 2 (formato Project CARS 2).

No jogo: Opcoes > Sistema > Shared Memory = "Project CARS 2".
Layout copiado do SharedMemory.h oficial (versao 14; a 13 e um prefixo dela).
"""
import ctypes
import mmap
import sys
import time

SHARED_MEMORY_NAME = "$pcars2$"
STRING_LENGTH_MAX = 64
STORED_PARTICIPANTS_MAX = 64
TYRE_COMPOUND_NAME_LENGTH_MAX = 40
TYRE_MAX = 4
VEC_MAX = 3

P = STORED_PARTICIPANTS_MAX
F4 = ctypes.c_float * TYRE_MAX
U4 = ctypes.c_uint * TYRE_MAX
V3 = ctypes.c_float * VEC_MAX
STR = ctypes.c_char * STRING_LENGTH_MAX

# Enums do header
GAME_STATES = ["saiu", "menu", "jogando", "pausado", "menu_com_tempo_correndo",
               "reiniciando", "replay", "replay_menu"]
SESSION_STATES = ["invalida", "treino", "teste", "classificacao", "volta_de_apresentacao",
                  "corrida", "time_attack"]
RACE_STATES = ["invalido", "nao_largou", "correndo", "terminou", "desclassificado",
               "abandonou", "dnf"]
PIT_MODES = ["pista", "entrando_no_box", "no_box", "saindo_do_box", "na_garagem",
             "saindo_da_garagem"]
PIT_SCHEDULES = ["nenhum", "pedido_pelo_piloto", "pedido_pelo_engenheiro", "por_dano",
                 "obrigatorio", "drive_through", "stop_and_go", "box_ocupado"]
BOX_PEDIDO = (1, 2, 3)  # pelo piloto, pelo engenheiro, por dano: o jogo ja espera o carro no box
FLAG_COLOURS = ["nenhuma", "verde", "azul", "branca_carro_lento", "branca_ultima_volta",
                "vermelha", "amarela", "amarela_dupla", "preta_e_branca",
                "preta_circulo_laranja", "preta", "quadriculada"]
TYRES = ["dianteiro_esquerdo", "dianteiro_direito", "traseiro_esquerdo", "traseiro_direito"]


class ParticipantInfo(ctypes.Structure):
    _fields_ = [
        ("mIsActive", ctypes.c_bool),
        ("mName", STR),
        ("mWorldPosition", V3),
        ("mCurrentLapDistance", ctypes.c_float),
        ("mRacePosition", ctypes.c_uint),
        ("mLapsCompleted", ctypes.c_uint),
        ("mCurrentLap", ctypes.c_uint),
        ("mCurrentSector", ctypes.c_int),
    ]


class SharedMemory(ctypes.Structure):
    _fields_ = [
        ("mVersion", ctypes.c_uint),
        ("mBuildVersionNumber", ctypes.c_uint),
        ("mGameState", ctypes.c_uint),
        ("mSessionState", ctypes.c_uint),
        ("mRaceState", ctypes.c_uint),
        ("mViewedParticipantIndex", ctypes.c_int),
        ("mNumParticipants", ctypes.c_int),
        ("mParticipantInfo", ParticipantInfo * P),
        ("mUnfilteredThrottle", ctypes.c_float),
        ("mUnfilteredBrake", ctypes.c_float),
        ("mUnfilteredSteering", ctypes.c_float),
        ("mUnfilteredClutch", ctypes.c_float),
        ("mCarName", STR),
        ("mCarClassName", STR),
        ("mLapsInEvent", ctypes.c_uint),
        ("mTrackLocation", STR),
        ("mTrackVariation", STR),
        ("mTrackLength", ctypes.c_float),
        ("mNumSectors", ctypes.c_int),
        ("mLapInvalidated", ctypes.c_bool),
        ("mBestLapTime", ctypes.c_float),
        ("mLastLapTime", ctypes.c_float),
        ("mCurrentTime", ctypes.c_float),
        ("mSplitTimeAhead", ctypes.c_float),
        ("mSplitTimeBehind", ctypes.c_float),
        ("mSplitTime", ctypes.c_float),
        ("mEventTimeRemaining", ctypes.c_float),
        ("mPersonalFastestLapTime", ctypes.c_float),
        ("mWorldFastestLapTime", ctypes.c_float),
        ("mCurrentSector1Time", ctypes.c_float),
        ("mCurrentSector2Time", ctypes.c_float),
        ("mCurrentSector3Time", ctypes.c_float),
        ("mFastestSector1Time", ctypes.c_float),
        ("mFastestSector2Time", ctypes.c_float),
        ("mFastestSector3Time", ctypes.c_float),
        ("mPersonalFastestSector1Time", ctypes.c_float),
        ("mPersonalFastestSector2Time", ctypes.c_float),
        ("mPersonalFastestSector3Time", ctypes.c_float),
        ("mWorldFastestSector1Time", ctypes.c_float),
        ("mWorldFastestSector2Time", ctypes.c_float),
        ("mWorldFastestSector3Time", ctypes.c_float),
        ("mHighestFlagColour", ctypes.c_uint),
        ("mHighestFlagReason", ctypes.c_uint),
        ("mPitMode", ctypes.c_uint),
        ("mPitSchedule", ctypes.c_uint),
        ("mCarFlags", ctypes.c_uint),
        ("mOilTempCelsius", ctypes.c_float),
        ("mOilPressureKPa", ctypes.c_float),
        ("mWaterTempCelsius", ctypes.c_float),
        ("mWaterPressureKPa", ctypes.c_float),
        ("mFuelPressureKPa", ctypes.c_float),
        ("mFuelLevel", ctypes.c_float),
        ("mFuelCapacity", ctypes.c_float),
        ("mSpeed", ctypes.c_float),
        ("mRpm", ctypes.c_float),
        ("mMaxRPM", ctypes.c_float),
        ("mBrake", ctypes.c_float),
        ("mThrottle", ctypes.c_float),
        ("mClutch", ctypes.c_float),
        ("mSteering", ctypes.c_float),
        ("mGear", ctypes.c_int),
        ("mNumGears", ctypes.c_int),
        ("mOdometerKM", ctypes.c_float),
        ("mAntiLockActive", ctypes.c_bool),
        ("mLastOpponentCollisionIndex", ctypes.c_int),
        ("mLastOpponentCollisionMagnitude", ctypes.c_float),
        ("mBoostActive", ctypes.c_bool),
        ("mBoostAmount", ctypes.c_float),
        ("mOrientation", V3),
        ("mLocalVelocity", V3),
        ("mWorldVelocity", V3),
        ("mAngularVelocity", V3),
        ("mLocalAcceleration", V3),
        ("mWorldAcceleration", V3),
        ("mExtentsCentre", V3),
        ("mTyreFlags", U4),
        ("mTerrain", U4),
        ("mTyreY", F4),
        ("mTyreRPS", F4),
        ("mTyreSlipSpeed", F4),
        ("mTyreTemp", F4),
        ("mTyreGrip", F4),
        ("mTyreHeightAboveGround", F4),
        ("mTyreLateralStiffness", F4),
        ("mTyreWear", F4),
        ("mBrakeDamage", F4),
        ("mSuspensionDamage", F4),
        ("mBrakeTempCelsius", F4),
        ("mTyreTreadTemp", F4),
        ("mTyreLayerTemp", F4),
        ("mTyreCarcassTemp", F4),
        ("mTyreRimTemp", F4),
        ("mTyreInternalAirTemp", F4),
        ("mCrashState", ctypes.c_uint),
        ("mAeroDamage", ctypes.c_float),
        ("mEngineDamage", ctypes.c_float),
        ("mAmbientTemperature", ctypes.c_float),
        ("mTrackTemperature", ctypes.c_float),
        ("mRainDensity", ctypes.c_float),
        ("mWindSpeed", ctypes.c_float),
        ("mWindDirectionX", ctypes.c_float),
        ("mWindDirectionY", ctypes.c_float),
        ("mCloudBrightness", ctypes.c_float),
        ("mSequenceNumber", ctypes.c_uint),
        ("mWheelLocalPositionY", F4),
        ("mSuspensionTravel", F4),
        ("mSuspensionVelocity", F4),
        ("mAirPressure", F4),
        ("mEngineSpeed", ctypes.c_float),
        ("mEngineTorque", ctypes.c_float),
        ("mWings", ctypes.c_float * 2),
        ("mHandBrake", ctypes.c_float),
        ("mCurrentSector1Times", ctypes.c_float * P),
        ("mCurrentSector2Times", ctypes.c_float * P),
        ("mCurrentSector3Times", ctypes.c_float * P),
        ("mFastestSector1Times", ctypes.c_float * P),
        ("mFastestSector2Times", ctypes.c_float * P),
        ("mFastestSector3Times", ctypes.c_float * P),
        ("mFastestLapTimes", ctypes.c_float * P),
        ("mLastLapTimes", ctypes.c_float * P),
        ("mLapsInvalidated", ctypes.c_bool * P),
        ("mRaceStates", ctypes.c_uint * P),
        ("mPitModes", ctypes.c_uint * P),
        ("mOrientations", V3 * P),
        ("mSpeeds", ctypes.c_float * P),
        ("mCarNames", STR * P),
        ("mCarClassNames", STR * P),
        ("mEnforcedPitStopLap", ctypes.c_int),
        ("mTranslatedTrackLocation", STR),
        ("mTranslatedTrackVariation", STR),
        ("mBrakeBias", ctypes.c_float),
        ("mTurboBoostPressure", ctypes.c_float),
        ("mTyreCompound", (ctypes.c_char * TYRE_COMPOUND_NAME_LENGTH_MAX) * TYRE_MAX),
        ("mPitSchedules", ctypes.c_uint * P),
        ("mHighestFlagColours", ctypes.c_uint * P),
        ("mHighestFlagReasons", ctypes.c_uint * P),
        ("mNationalities", ctypes.c_uint * P),
        ("mSnowDensity", ctypes.c_float),
        ("mSessionDuration", ctypes.c_float),
        ("mSessionAdditionalLaps", ctypes.c_int),
        ("mTyreTempLeft", F4),
        ("mTyreTempCenter", F4),
        ("mTyreTempRight", F4),
        ("mDrsState", ctypes.c_uint),
        ("mRideHeight", F4),
        ("mJoyPad0", ctypes.c_uint),
        ("mDPad", ctypes.c_uint),
        ("mAntiLockSetting", ctypes.c_int),
        ("mTractionControlSetting", ctypes.c_int),
        ("mErsDeploymentMode", ctypes.c_int),
        ("mErsAutoModeEnabled", ctypes.c_bool),
        ("mClutchTemp", ctypes.c_float),
        ("mClutchWear", ctypes.c_float),
        ("mClutchOverheated", ctypes.c_bool),
        ("mClutchSlipping", ctypes.c_bool),
        ("mYellowFlagState", ctypes.c_int),
        # Campos da versao 14 (o jogo pode publicar so a 13; lemos o que existir)
        ("mSessionIsPrivate", ctypes.c_bool),
        ("mLaunchStage", ctypes.c_int),
    ]


SEQ_OFFSET = SharedMemory.mSequenceNumber.offset
V13_SIZE = SharedMemory.mSessionIsPrivate.offset  # bytes ate o fim da versao 13


def texto(raw):
    """Converte char[] do jogo em str."""
    if isinstance(raw, (bytes, bytearray)):
        b = bytes(raw)
    else:
        b = bytes(raw)
    return b.split(b"\x00", 1)[0].decode("utf-8", errors="replace").strip()


def nome_enum(lista, valor):
    return lista[valor] if 0 <= valor < len(lista) else str(valor)


class _VisaoMemoria:
    """View somente leitura de um mapeamento nomeado que ja existe (Windows)."""

    def __init__(self, handle, endereco, tamanho):
        self._h, self._end, self.tamanho, self._pos = handle, endereco, tamanho, 0

    @classmethod
    def abrir(cls, nome, tamanhos):
        k32 = ctypes.WinDLL("kernel32", use_last_error=True)
        k32.OpenFileMappingW.restype = ctypes.c_void_p
        k32.OpenFileMappingW.argtypes = [ctypes.c_uint32, ctypes.c_int, ctypes.c_wchar_p]
        k32.MapViewOfFile.restype = ctypes.c_void_p
        k32.MapViewOfFile.argtypes = [ctypes.c_void_p, ctypes.c_uint32, ctypes.c_uint32,
                                      ctypes.c_uint32, ctypes.c_size_t]
        k32.UnmapViewOfFile.argtypes = [ctypes.c_void_p]
        k32.CloseHandle.argtypes = [ctypes.c_void_p]
        FILE_MAP_READ = 0x0004
        h = k32.OpenFileMappingW(FILE_MAP_READ, False, nome)
        if not h:
            return None
        for tam in tamanhos:
            end = k32.MapViewOfFile(h, FILE_MAP_READ, 0, 0, tam)
            if end:
                v = cls(h, end, tam)
                v._k32 = k32
                return v
        k32.CloseHandle(h)
        return None

    def seek(self, pos):
        self._pos = pos

    def read(self, n):
        n = max(0, min(n, self.tamanho - self._pos))
        dados = ctypes.string_at(self._end + self._pos, n)
        self._pos += n
        return dados

    def close(self):
        if self._end:
            self._k32.UnmapViewOfFile(self._end)
            self._k32.CloseHandle(self._h)
            self._end = None


class AMS2Reader:
    """Abre a memoria compartilhada e devolve copias consistentes."""

    def __init__(self):
        self._mm = None      # objeto com seek/read (view da memoria do jogo)
        self._size = None

    def _abrir(self):
        if sys.platform != "win32":
            raise RuntimeError("A memoria compartilhada do AMS2 so existe no Windows.")
        # Importante: so ABRE o mapeamento que o jogo criou. mmap.mmap(-1, ..., tagname)
        # cria um novo (somente leitura) quando o jogo ainda nao esta aberto, e ai o
        # jogo nao consegue escrever nele: a telemetria fica zerada ate reiniciar tudo.
        self._mm = _VisaoMemoria.abrir(SHARED_MEMORY_NAME, (ctypes.sizeof(SharedMemory), V13_SIZE))
        if self._mm is None:
            raise RuntimeError(
                "Nao achei a memoria do AMS2. Abra o jogo e ligue Opcoes > Sistema > "
                "Shared Memory = 'Project CARS 2'.")
        self._size = self._mm.tamanho

    def ler(self, tentativas=20):
        """Devolve um SharedMemory copiado sem leitura no meio de uma escrita."""
        if self._mm is None:
            self._abrir()
        ultimo = None
        for _ in range(tentativas):
            self._mm.seek(0)
            dados = self._mm.read(self._size)
            seq = int.from_bytes(dados[SEQ_OFFSET:SEQ_OFFSET + 4], "little")
            # Numero impar = jogo escrevendo; confere se nao mudou durante a copia
            self._mm.seek(SEQ_OFFSET)
            seq2 = int.from_bytes(self._mm.read(4), "little")
            ultimo = dados
            if seq % 2 == 0 and seq == seq2:
                break
            time.sleep(0.001)
        buf = bytearray(ctypes.sizeof(SharedMemory))
        buf[:len(ultimo)] = ultimo
        return SharedMemory.from_buffer_copy(bytes(buf))

    def fechar(self):
        if self._mm is not None:
            self._mm.close()
            self._mm = None
