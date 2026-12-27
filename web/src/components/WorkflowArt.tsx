import type { BusinessWorkflowType } from "../types/api";

// Shared isometric baseline for the three workflow illustrations.
export function WorkflowArt({ type }: { type: BusinessWorkflowType }) {
  const id = type;
  const colors = {
    pr_review: ["#b9a9ff", "#785afa", "#5131d4"],
    onboarding: ["#88e9d7", "#23bfa9", "#087f80"],
    architecture_governance: ["#9dcfff", "#5694ff", "#305ddb"],
  }[type];
  const face = `url(#${id}-face)`;
  const light = `url(#${id}-light)`;
  const edge = `url(#${id}-edge)`;
  return (
    <svg aria-hidden viewBox="0 0 144 120" fill="none" className="workflow-art">
      <defs>
        <linearGradient id={id + "-face"} x1="0" x2=".8" y2="1">
          <stop stopColor={colors[0]}/><stop offset=".58" stopColor={colors[1]}/><stop offset="1" stopColor={colors[2]}/>
        </linearGradient>
        <linearGradient id={id + "-light"} x1="0" x2=".65" y2="1">
          <stop stopColor="white"/><stop offset="1" stopColor={colors[0]}/>
        </linearGradient>
        <linearGradient id={id + "-edge"} x1="0" x2="1" y2=".4">
          <stop stopColor={colors[1]}/><stop offset="1" stopColor={colors[2]}/>
        </linearGradient>
        <pattern id={id + "-grid"} width="40" height="22" patternUnits="userSpaceOnUse">
          <path d="M0 0 40 22M40 0 0 22" stroke={colors[0]} strokeWidth=".7"/>
          <circle cx="20" cy="11" r="1.4" fill={colors[1]}/>
        </pattern>
        <radialGradient id={id + "-glow"}>
          <stop stopColor={colors[1]} stopOpacity=".28"/><stop offset="1" stopColor={colors[0]} stopOpacity="0"/>
        </radialGradient>
      </defs>
      <ellipse cx="76" cy="79" rx="67" ry="38" fill={`url(#${id}-glow)`}/>
      <path d="m1 77 90-50 53 26v37l-57 30H59Z" opacity=".36" fill={`url(#${id}-grid)`}/>
      {type === "pr_review" && <>
        <g transform="matrix(1 -.32 0 1 48 34)">
          <rect width="64" height="58" rx="8" fill={colors[0]}/>
          <rect x="-4" width="64" height="58" rx="8" fill={light} stroke="white"/>
        </g>
        <g transform="matrix(1 -.32 0 1 32 46)">
          <rect x="5" y="1" width="67" height="58" rx="8" fill={edge}/>
          <rect width="67" height="58" rx="8" fill={face} stroke={colors[0]}/>
          <path d="M1 14H66" stroke="white" strokeOpacity=".42"/>
          {[9,16,23].map(x => <circle key={x} cx={x} cy="7" r="1.8" fill="white" opacity=".95"/>)}
          <path d="m22 28-8 8 8 7m22-15 8 8-8 7M36 25l-6 21" stroke="white" strokeWidth="3.8" strokeLinecap="round" strokeLinejoin="round"/>
        </g>
        <g transform="translate(101 81) rotate(-11)">
          <circle cx="3" cy="1" r="15" fill={colors[0]}/>
          <circle r="15" fill="white" stroke={colors[0]}/>
          <path d="m-6 0 4 4 8-8" stroke={colors[1]} strokeWidth="3.6" strokeLinecap="round" strokeLinejoin="round"/>
        </g>
      </>}
      {type === "onboarding" && <g strokeLinejoin="round">
        <path d="m21 47 52 25 52-25v30L73 104 21 77Z" fill={edge}/>
        <path d="M25 48 73 72l48-24v24L73 98 25 74Z" fill={light}/>
        <path d="M73 72v26l48-26V48Z" fill={colors[0]}/>
        <path d="m21 47 52-26 52 26-52 29Z" fill={face} stroke={colors[0]}/>
        <path d="m25 45 43-23 6 4-1 44C65 61 49 55 25 45" fill={light} stroke="white"/>
        <path d="m73 70 44-25q-13-18-36-25L39 41q26 8 34 29Z" fill="white" stroke={colors[0]}/>
        <path d="M73 70q5-24 43-42l5 16-48 26Z" fill={light} stroke="white"/>
        <path d="M73 70q-1-26-42-40l-5 14Z" fill="#effffc" stroke={colors[0]}/>
        <path d="m35 40 18 9m-19-4 26 13m27-6 24-14M94 53l18-10" stroke={colors[1]} strokeWidth="2" strokeLinecap="round" opacity=".7"/>
        <path d="m87 69 11-6v27l-6-2-5 8Z" fill={edge}/>
      </g>}
      {type === "architecture_governance" && <g stroke="white" strokeWidth=".8" strokeLinejoin="round">
        <path d="m21 60 53 27 52-27v7L74 95 21 67Z" fill={light}/>
        <path d="m21 60 53-26 52 26-52 27Z" fill={light}/>
        {[[47,53],[100,53],[74,69],[74,27]].map(([x,y], i) =>
          <g key={i} transform={`translate(${x} ${y})`}>
            <path d="m-21 0 21-11 21 11L0 11Z" fill={light}/>
            <path d="m-21 0 21 11v23l-21-11Z" fill={i===2 ? face : colors[0]}/>
            <path d="m0 11 21-11v23L0 34Z" fill={i===2 ? edge : face}/>
          </g>
        )}
      </g>}
    </svg>
  );
}
