"""Diagnostico: quais dados o AMS2 realmente preenche em cada carro (v0.16).

Guarda o minimo e o maximo de cada campo em %APPDATA%/AMS2 Engenheiro/campos.json, separado por carro.
Campo que ficou sempre no mesmo valor provavelmente nao e usado pelo jogo naquele carro.
Roda dentro do lock da Telemetria.
"""
import json

import ams2_shm as shm

MEUS = ["mLastOpponentCollisionIndex", "mLastOpponentCollisionMagnitude", "mTyreFlags", "mTerrain", "mTyreRPS",
        "mWindSpeed", "mWindDirectionX", "mWindDirectionY", "mSuspensionTravel", "mSuspensionVelocity", "mRideHeight",
        "mEngineTorque", "mMaxRPM", "mRpm", "mNumGears", "mClutch", "mWings", "mBrakeBias", "mAntiLockSetting",
        "mAntiLockActive", "mTractionControlSetting", "mCarFlags", "mClutchTemp", "mClutchWear", "mClutchOverheated",
        "mClutchSlipping", "mYellowFlagState", "mLaunchStage", "mHighestFlagColour", "mHighestFlagReason",
        "mPitSchedule", "mCrashState", "mLocalAcceleration", "mLocalVelocity", "mAngularVelocity", "mSteering",
        "mRainDensity", "mNumSectors", "mTyreTempLeft", "mTyreTempCenter", "mTyreTempRight"]
RIVAIS = ["mCurrentSector1Times", "mCurrentSector2Times", "mCurrentSector3Times", "mFastestSector1Times",
          "mFastestSector2Times", "mFastestSector3Times", "mPitSchedules", "mHighestFlagColours",
          "mHighestFlagReasons", "mSpeeds"]


class Campos:
    def __init__(self, arquivo=None):
        self.arquivo = arquivo
        self.dados = {}
        self.tick = self.gravado = -1e9
        if arquivo and arquivo.exists():
            try:
                self.dados = json.loads(arquivo.read_text(encoding="utf-8"))
            except Exception:
                self.dados = {}

    def atualizar(self, tel, d, agora):
        if d.mGameState != 2 or d.mPitMode != 0 or agora - self.tick < 0.5:
            return
        self.tick = agora
        carro = shm.texto(d.mCarName)
        if not carro:
            return
        reg = self.dados.setdefault(carro, {"versao_memoria": d.mVersion, "campos": {}})["campos"]
        for nome in MEUS:
            v = getattr(d, nome)
            self._anotar(reg, nome, [float(x) for x in v] if hasattr(v, "__len__") else [float(v)])
        j = tel._jogador_idx(d)
        n = max(0, min(d.mNumParticipants, shm.STORED_PARTICIPANTS_MAX))
        outros = [i for i in range(n) if i != j and d.mParticipantInfo[i].mIsActive]
        if outros:
            for nome in RIVAIS:
                v = getattr(d, nome)
                self._anotar(reg, "rivais." + nome, [float(v[i]) for i in outros])
        if agora - self.gravado > 60:
            self.gravado = agora
            if self.arquivo:
                self.arquivo.write_text(json.dumps(self.dados, ensure_ascii=False, indent=1), encoding="utf-8")

    @staticmethod
    def _anotar(reg, nome, valores):
        lo, hi = min(valores), max(valores)
        ant = reg.get(nome)
        reg[nome] = [round(lo, 4), round(hi, 4)] if ant is None else [min(ant[0], round(lo, 4)), max(ant[1], round(hi, 4))]
