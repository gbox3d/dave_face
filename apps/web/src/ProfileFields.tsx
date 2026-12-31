type Props = {
  prefix: "enroll" | "account";
  userId: string;
  introduction: string;
  disabled: boolean;
  onId: (id: string) => void;
  onIntro: (text: string) => void;
};

export function ProfileFields({ prefix, userId, introduction, disabled, onId, onIntro }: Props) {
  const introId = prefix === "account" ? "account-introduction" : "introduction";
  return (
    <>
      <div className="field">
        <label htmlFor={prefix + "-id"}>사용자 ID</label>
        <input id={prefix + "-id"} value={userId} onChange={e => onId(e.target.value.trim())}
               required maxLength={32} pattern="[가-힣A-Za-z0-9_\-]{1,32}" autoCapitalize="none" spellCheck={false}
               autoComplete="off" title="한글, 영문, 숫자, _ 또는 -로 1~32자까지 입력하세요."
               placeholder="예) 김민수" aria-describedby="id-rule" disabled={disabled} />
        <small id="id-rule">한글, 영문, 숫자, 밑줄 또는 하이픈으로 최대 32자</small>
      </div>
      <div className="field">
        <div className="row spread">
          <label htmlFor={introId}>자기소개 <small>선택</small></label>
          <small>{introduction.length} / 200</small>
        </div>
        <textarea id={introId} value={introduction} rows={3} maxLength={200} autoComplete="off" spellCheck={false}
                  disabled={disabled} onChange={e => onIntro(e.target.value)}
                  placeholder="인식 결과에 표시할 소개를 적어 주세요." />
      </div>
    </>
  );
}
