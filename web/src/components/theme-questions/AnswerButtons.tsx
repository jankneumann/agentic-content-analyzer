import { Button } from "@/components/ui/button"
import type { ThemeAnswer, ThemeQuestion } from "@/lib/api/theme-questions"

interface AnswerButtonsProps {
  question: ThemeQuestion
  onAnswer: (question: ThemeQuestion, answer: ThemeAnswer) => void
  size?: "sm"
}

const FITS: [ThemeAnswer, string][] = [["yes", "Yes"], ["no", "No"], ["unsure", "Not sure"]]
const MEANS: [ThemeAnswer, string][] = [["none", "No theme fits"], ["unsure", "Not sure"]]

export function AnswerButtons({ question, onAnswer, size }: AnswerButtonsProps) {
  return (
    <div className="flex shrink-0 flex-wrap gap-2">
      {(question.theme ? FITS : MEANS).map(([value, label]) => (
        <Button
          key={value}
          size={size}
          variant={question.answer === value ? "default" : "outline"}
          aria-pressed={question.answer === value}
          onClick={() => onAnswer(question, value)}
        >
          {label}
        </Button>
      ))}
    </div>
  )
}
