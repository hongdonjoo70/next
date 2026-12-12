import EnglishStudyApp from '../EnglishStudyApp';

// 영어 공부(app-11)와 동일한 장소·상황·그림을 사용하고 대화 언어만 바꿉니다.
export default function FrenchStudyApp(props) {
  return <EnglishStudyApp {...props} language="fr" />;
}
