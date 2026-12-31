const icons = {
  camera: "M3 9a2 2 0 0 1 2-2h2l2-3h6l2 3h2a2 2 0 0 1 2 2v9a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2z M16 13a4 4 0 1 1-8 0 4 4 0 1 1 8 0Z",
  image: "M5 3h14q2 0 2 2v14q0 2-2 2H5q-2 0-2-2V5q0-2 2-2Z M3 16l5-5 4 4 3-3 6 6M15.5 7a1 1 0 1 0 0 2 1 1 0 1 0 0-2",
  user: "M16 7a4 4 0 1 1-8 0 4 4 0 1 1 8 0M4 21v-1a6 6 0 0 1 6-6h4a6 6 0 0 1 6 6v1",
  add: "M14 7a4 4 0 1 1-8 0 4 4 0 1 1 8 0M3 21v-1a6 6 0 0 1 6-6h2q2 0 3 1M16 10h6m-3-3v6",
  close: "M6 6l12 12M6 18 18 6",
  shield: "m12 2 8 3v6c0 5-3.7 8.5-8 11-4.3-2.5-8-6-8-11V5zM8.5 11.5l2.5 2.5 4.5-5",
  scan: "M3 8V5q0-2 2-2h3m8 0h3q2 0 2 2v3M3 16v3q0 2 2 2h3m8 0h3q2 0 2-2v-3M8 9v2m8-2v2m-8 3q4 5 8 0",
  compare: "M3 8h17l-4-4M21 16H4l4 4",
  stop: "M5 5h14v14H5z",
  trash: "M3 6h18M9 6V3h6v3M5 6l1 14a1 1 0 0 0 1 1h10a1 1 0 0 0 1-1l1-14M10 10v7m4-7v7",
  check: "M4 12l5 5L20 6",
  accounts: "M13 8a4 4 0 1 1-8 0 4 4 0 1 1 8 0M2 21v-1c0-3 3-5 7-5s7 2 7 5v1M16 4a4 4 0 0 1 0 8M18 15c2.4.7 4 2.5 4 5v1",
  lock: "M5 10h14a1 1 0 0 1 1 1v9a1 1 0 0 1-1 1H5a1 1 0 0 1-1-1v-9a1 1 0 0 1 1-1ZM7 10V7a5 5 0 0 1 10 0v3M12 14v3",
  edit: "m4 16 12-12a2.83 2.83 0 0 1 4 4L8 20l-5 1zM14 6l4 4M13 21h8",
  search: "M18 10a8 8 0 1 1-16 0 8 8 0 1 1 16 0ZM16 16l5 5",
  refresh: "M20 5v6h-6M20 11a8 8 0 1 0-1 5",
};

export function Icon({ name }: { name: keyof typeof icons }) {
  return (
    <svg aria-hidden="true" className="icon" viewBox="0 0 24 24" fill="none" stroke="currentColor"
         strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round">
      <path d={icons[name]} />
    </svg>
  );
}

// 카메라 대기 화면용 도형. 등록 사진이나 사용자 데이터는 사용하지 않는다.
export function FaceGuide() {
  return (
    <svg className="face-guide" aria-hidden="true" viewBox="0 0 240 240" fill="none">
      <path stroke="#babfff" strokeWidth="2.5" strokeLinecap="round"
            d="M18 57V35q0-13 13-13h22M187 22h22q13 0 13 13v22M18 183v22q0 13 13 13h22M187 218h22q13 0 13-13v-22"/>
      {[1, -1].map(side => (
        <g key={side} transform={side < 0 ? "translate(240) scale(-1 1)" : ""} strokeLinejoin="round">
          <path stroke="#9eaaff" strokeWidth="1.35" fill="#909ffd" fillOpacity=".05"
                d="M120 33 91 37 68 53 56 79 57 110 62 140 72 163 92 184 109 196 120 198"/>
          <path stroke="#8795e1" strokeOpacity=".52" strokeWidth=".85"
                d="M120 33 99 60 91 37 77 78 68 53 99 60 120 65M56 79 77 78 99 60 111 90 120 65M120 94 111 90 77 78 68 94 56 79M57 110 68 94 76 103 62 140 85 128 76 103 94 109 85 128 109 133 94 109 110 104 111 90M57 110 76 103 68 94 111 90M62 140 88 150 85 128 102 156 109 133 110 104 120 94M120 140 109 133 120 127M72 163 88 150 92 184 102 156 88 150M109 196 107 170 92 184 72 163M120 182 107 170 102 156 120 140M109 196 120 182"/>
          <path stroke="#c1caff" strokeWidth="1.6" strokeLinecap="round"
                d="M68 94 88 86 106 92M76 103 92 99 106 104 94 109 76 103M114 106 106 132 120 138M120 155 112 154 99 158 112 165 120 166M99 158 120 159"/>
          {[[91,37],[68,53],[56,79],[99,60],[77,78],[68,94],[111,90],[76,103],[94,109],[57,110],[62,140],
            [85,128],[106,132],[72,163],[99,158],[92,184],[109,196],[107,170]].map(([x,y]) =>
            <circle key={x + "-" + y} cx={x} cy={y} r="1.85" fill="#cbd4ff" />)}
        </g>
      ))}
      <path d="M120 33V94M120 139v15m0 12v32" stroke="#8795e1" strokeOpacity=".45" />
      <path className="beam" d="M32 120h176" stroke="#aebfff" strokeWidth="1.6" />
    </svg>
  );
}
