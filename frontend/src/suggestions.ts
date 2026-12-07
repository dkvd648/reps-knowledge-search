import { Play, User } from "./api";

const QUESTION_TEMPLATES = [
  (title: string) => `What are the key points of ${title}?`,
  (title: string) => `How should I position ${title}?`,
  (title: string) => `What should I know before discussing ${title}?`,
  (title: string) => `Summarize the materials for ${title}.`,
  (title: string) => `Which details matter most in ${title}?`,
];

export function sortReps(people: User[]): User[] {
  return people.slice().sort((left, right) => {
    const leftReady = left.is_active && left.plays.length > 0 ? 0 : 1;
    const rightReady = right.is_active && right.plays.length > 0 ? 0 : 1;
    if (leftReady !== rightReady) return leftReady - rightReady;
    if (left.display_name < right.display_name) return -1;
    if (left.display_name > right.display_name) return 1;
    return 0;
  });
}

export function firstRepWithPlays(people: User[]): User | undefined {
  return people.find((person) => person.is_active && person.plays.length > 0);
}

export function playQuestions(title: string): string[] {
  const name = title.trim();
  if (!name) return [];
  return [`What are the key points of ${name}?`, `How should I position ${name}?`];
}

export function suggestedQuestions(plays: Play[]): string[] {
  const titles: string[] = [];
  for (const play of plays) {
    const title = play.title.trim();
    if (!title) continue;
    if (titles.indexOf(title) !== -1) continue;
    titles.push(title);
  }
  const questions: string[] = [];
  for (const template of QUESTION_TEMPLATES) {
    for (const title of titles) {
      if (questions.length >= 5) return questions;
      questions.push(template(title));
    }
  }
  return questions;
}
